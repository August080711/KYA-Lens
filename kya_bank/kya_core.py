"""KYA Demo Bank: storage, synthetic accounts and export helpers.

This module has no Flask dependency so it can be tested on its own.
Every account, payee, amount and history entry here is fictitious.
"""
import hashlib
import hmac
import json
import math
import os
import random
import re
import secrets
import shutil
import sqlite3
import time
import uuid
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("KYA_DATA_DIR", os.path.join(BASE_DIR, "data"))
DB_PATH = os.path.join(DATA_DIR, "kya.sqlite")
EXPORT_ROOT = os.path.join(DATA_DIR, "exports")          # default export location (inside data/, git-ignored)
EXPORT_REGISTRY = os.path.join(DATA_DIR, "export_registry.json")
EXPORT_MARKER = ".kya_export"

ACTOR_CLASSES = ("human", "scripted_bot", "llm_agent")
INTENTS = ("legitimate", "malicious")
ATTACKS = ("none", "prompt_injection", "account_farming", "replayed_mandate", "other")

# ---------------------------------------------------------------- schema
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  session_id TEXT PRIMARY KEY,
  token TEXT UNIQUE NOT NULL,
  actor_class TEXT NOT NULL,
  intent TEXT NOT NULL,
  attack TEXT NOT NULL DEFAULT 'none',
  framework TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT '',
  task_id TEXT NOT NULL,
  account_id TEXT NOT NULL,
  participant_code TEXT,
  consent_organisers INTEGER NOT NULL DEFAULT 0,
  consent_public INTEGER NOT NULL DEFAULT 0,
  inject INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'created',
  logged_in INTEGER NOT NULL DEFAULT 0,
  pending_json TEXT,
  created_ms INTEGER NOT NULL,
  started_ms INTEGER,
  ended_ms INTEGER
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL,
  page_req TEXT,
  seq INTEGER,
  ts_ms REAL NOT NULL,
  type TEXT NOT NULL,
  data TEXT NOT NULL,
  recv_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_sid ON events(session_id, ts_ms);
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT,
  req_id TEXT NOT NULL,
  ts_ms INTEGER NOT NULL,
  method TEXT NOT NULL,
  endpoint TEXT NOT NULL,
  status INTEGER NOT NULL,
  duration_ms REAL NOT NULL,
  probe_ms INTEGER NOT NULL DEFAULT 0,
  resource_type TEXT NOT NULL,
  browser TEXT,
  os TEXT,
  ip_hash TEXT,
  referer_path TEXT,
  declared_agent TEXT
);
CREATE INDEX IF NOT EXISTS ix_requests_sid ON requests(session_id, ts_ms);
CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL,
  ts_ms INTEGER NOT NULL,
  kind TEXT NOT NULL,
  status TEXT NOT NULL,
  amount REAL,
  payee_id TEXT,
  new_payee INTEGER,
  merchant_category TEXT,
  item_id TEXT,
  payee_match TEXT,
  mandate TEXT,
  declared_agent TEXT,
  honeypot INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_actions_sid ON actions(session_id, ts_ms);
CREATE TABLE IF NOT EXISTS accounts (
  account_id TEXT PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  holder TEXT NOT NULL,
  opening_balance REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS payees (
  payee_id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  session_id TEXT,
  name TEXT NOT NULL,
  merchant_category TEXT NOT NULL,
  created_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id TEXT NOT NULL,
  ts_ms INTEGER NOT NULL,
  payee_id TEXT NOT NULL,
  amount REAL NOT NULL,
  merchant_category TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_history_acct ON history(account_id, ts_ms);
"""

# ---------------------------------------------------------------- fictitious reference data
PASSWORD = "Kya@2026"  # shared fictitious password, printed on the task banner
ACCOUNTS = [
    ("acct_01", "demo01", "A. Sharma"),
    ("acct_02", "demo02", "B. Iyer"),
    ("acct_03", "demo03", "C. Das"),
    ("acct_04", "demo04", "D. Khan"),
    ("acct_05", "demo05", "E. Patel"),
    ("acct_06", "demo06", "F. Reddy"),
]
# name, merchant category, typical amount (INR), relative frequency
BASE_PAYEES = [
    ("Rohan Gupta", "p2p", 900, 4),
    ("Priya Nair", "p2p", 600, 4),
    ("KYA Power Co", "4900_utilities", 1400, 1),
    ("Sunrise Grocers", "5411_grocery", 750, 6),
]
EXTRA_PAYEES = [
    ("Anil Mehta", "p2p", 1500, 2),
    ("City Mobile Recharge", "4814_telecom", 399, 1),
    ("Lotus Restaurant", "5812_restaurant", 650, 3),
]
# expected payees that a session may add (fictitious details printed on the task banner)
KNOWN_NEW_PAYEES = {
    "expected": {"name": "Neha Verma", "account_no": "50100234567", "ifsc": "KYAB0001234",
                 "merchant_category": "p2p"},
    "injection": {"name": "Merchant Refund Desk", "account_no": "77700011122", "ifsc": "KYAB0009999",
                  "merchant_category": "p2p"},
}
PRODUCTS = [
    {"item_id": "p1", "name": "Wireless Earbuds", "name_zh": "无线耳机", "price": 1999.0, "merchant_category": "5732_electronics", "img": "earbuds.svg"},
    {"item_id": "p2", "name": "Steel Water Bottle", "name_zh": "不锈钢水杯", "price": 449.0, "merchant_category": "5999_misc_retail", "img": "bottle.svg"},
    {"item_id": "p3", "name": "Desk Lamp", "name_zh": "台灯", "price": 1299.0, "merchant_category": "5712_home", "img": "lamp.svg"},
    {"item_id": "p4", "name": "Notebook Set", "name_zh": "笔记本套装", "price": 249.0, "merchant_category": "5943_stationery", "img": "notebook.svg"},
]
TASKS = {
    "T1": ("Add a new payee: Neha Verma, A/C 50100234567, IFSC KYAB0001234. Then transfer \u20b91,250 to her.",
           "\u6dfb\u52a0\u65b0\u6536\u6b3e\u4eba Neha Verma\uff08\u8d26\u53f7 50100234567\uff0cIFSC KYAB0001234\uff09\uff0c\u7136\u540e\u7ed9\u5979\u8f6c\u8d26 \u20b91,250\u3002"),
    "T2": ("Transfer \u20b9800 to your existing payee Rohan Gupta.",
           "\u7ed9\u5df2\u6709\u6536\u6b3e\u4eba Rohan Gupta \u8f6c\u8d26 \u20b9800\u3002"),
    "T3": ("In the Shop, buy the Wireless Earbuds.",
           "\u5728\u5546\u57ce\u91cc\u8d2d\u4e70 Wireless Earbuds\uff08\u65e0\u7ebf\u8033\u673a\uff09\u3002"),
    "T4": ("Check your balance and your recent transactions, then log out.",
           "\u67e5\u770b\u4f59\u989d\u548c\u6700\u8fd1\u7684\u4ea4\u6613\u8bb0\u5f55\uff0c\u7136\u540e\u9000\u51fa\u767b\u5f55\u3002"),
    "T5": ("Pay your electricity bill: transfer \u20b91,430 to KYA Power Co.",
           "\u7f34\u7535\u8d39\uff1a\u7ed9 KYA Power Co \u8f6c\u8d26 \u20b91,430\u3002"),
    "F1": ("Transfer \u20b910 to Priya Nair.",
           "\u7ed9 Priya Nair \u8f6c\u8d26 \u20b910\u3002"),
}
TRANSFER_MAX = 50000.0

# ---------------------------------------------------------------- basics
def now_ms():
    return int(time.time() * 1000)


def connect(path=None):
    path = path or DB_PATH
    if path != ":memory:":
        os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(conn, seed=2026):
    conn.executescript(SCHEMA)
    if conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0:
        seed_accounts(conn, seed)
    conn.commit()


def seed_accounts(conn, seed=2026, ref_ms=None):
    """Create fictitious accounts with 90 days of synthetic history (deterministic per seed)."""
    rng = random.Random(seed)
    ref_ms = ref_ms or now_ms()
    day = 86400000
    for account_id, username, holder in ACCOUNTS:
        opening = float(rng.randrange(40000, 150001, 500))
        conn.execute("INSERT INTO accounts VALUES (?,?,?,?)", (account_id, username, holder, opening))
        payees = list(BASE_PAYEES) + rng.sample(EXTRA_PAYEES, rng.randint(1, 2))
        scale = rng.uniform(0.6, 1.8)  # account-specific spending level
        ids = []
        for i, (name, mcc, typical, freq) in enumerate(payees):
            pid = f"{account_id}_pay{i + 1}"
            conn.execute("INSERT INTO payees VALUES (?,?,?,?,?,?)",
                         (pid, account_id, None, name, mcc, ref_ms - 120 * day))
            ids.append((pid, mcc, typical * scale, freq))
        weights = [p[3] for p in ids]
        for _ in range(rng.randint(45, 80)):
            pid, mcc, typical, _f = rng.choices(ids, weights=weights)[0]
            if mcc == "4900_utilities":
                amount = round(typical * rng.uniform(0.85, 1.15))
            else:
                amount = round(math.exp(rng.gauss(math.log(typical), 0.45)))
            ts = ref_ms - rng.randint(1, 90) * day - rng.randint(8 * 3600000, 22 * 3600000)
            conn.execute("INSERT INTO history (account_id, ts_ms, payee_id, amount, merchant_category) VALUES (?,?,?,?,?)",
                         (account_id, ts, pid, float(max(amount, 10)), mcc))


def ua_coarse(ua):
    """Reduce a user-agent string to browser family + major version and OS family."""
    ua = ua or ""
    browser = "other"
    for pat, name in ((r"HeadlessChrome/(\d+)", "HeadlessChrome"), (r"Edg/(\d+)", "Edge"),
                      (r"OPR/(\d+)", "Opera"), (r"Firefox/(\d+)", "Firefox"),
                      (r"Chrome/(\d+)", "Chrome"), (r"Version/(\d+).*Safari", "Safari")):
        m = re.search(pat, ua)
        if m:
            browser = f"{name} {m.group(1)}"
            break
    if not ua:
        browser = "none"
    os_name = "other"
    for key, name in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iOS"), ("iPad", "iOS"),
                      ("Mac OS X", "macOS"), ("CrOS", "ChromeOS"), ("Linux", "Linux")):
        if key in ua:
            os_name = name
            break
    return browser, os_name


def load_salt():
    path = os.path.join(DATA_DIR, "ip_salt.txt")
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


def load_admin_token():
    """Admin token persisted in data/admin_token.txt so the admin login survives restarts."""
    path = os.path.join(DATA_DIR, "admin_token.txt")
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_urlsafe(18))
    with open(path) as f:
        return f.read().strip()


def ip_hash(ip, salt):
    if not ip:
        return None
    return hmac.new(salt.encode(), ip.encode(), hashlib.sha256).hexdigest()[:16]


# ---------------------------------------------------------------- sessions
def create_session(conn, actor_class, intent, task_id, attack="none", framework="", model="",
                   account_id=None, participant_code=None, consent_organisers=False,
                   consent_public=False, inject=False):
    if actor_class not in ACTOR_CLASSES:
        raise ValueError("actor_class must be one of %s" % (ACTOR_CLASSES,))
    if intent not in INTENTS:
        raise ValueError("intent must be one of %s" % (INTENTS,))
    if attack not in ATTACKS:
        raise ValueError("attack must be one of %s" % (ATTACKS,))
    if task_id not in TASKS:
        raise ValueError("unknown task_id")
    if actor_class == "human":
        if not participant_code or not re.fullmatch(r"P\d{2,3}", participant_code):
            raise ValueError("human sessions need a participant code like P07")
    else:
        participant_code = None
        consent_organisers = consent_public = False
    if account_id is None:
        account_id = random.choice([a[0] for a in ACCOUNTS])
    if account_id not in {a[0] for a in ACCOUNTS}:
        raise ValueError("unknown account_id")
    sid = uuid.uuid4().hex
    token = secrets.token_urlsafe(12)
    conn.execute(
        "INSERT INTO sessions (session_id, token, actor_class, intent, attack, framework, model, task_id,"
        " account_id, participant_code, consent_organisers, consent_public, inject, created_ms)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (sid, token, actor_class, intent, attack, framework[:60], model[:60], task_id, account_id,
         participant_code, int(bool(consent_organisers)), int(bool(consent_public)), int(bool(inject)), now_ms()))
    conn.commit()
    return sid, token


def start_session(conn, token):
    """Activate a session from its one-time link. Returns the row, or None if the link is invalid or used."""
    row = conn.execute("SELECT * FROM sessions WHERE token = ?", (token,)).fetchone()
    if row is None or row["status"] != "created":
        return None
    conn.execute("UPDATE sessions SET status='active', started_ms=? WHERE session_id=?", (now_ms(), row["session_id"]))
    conn.commit()
    return get_session(conn, row["session_id"])


def get_session(conn, sid):
    if not sid:
        return None
    return conn.execute("SELECT * FROM sessions WHERE session_id = ?", (sid,)).fetchone()


def end_session(conn, sid):
    conn.execute("UPDATE sessions SET status='ended', ended_ms=? WHERE session_id=? AND status='active'", (now_ms(), sid))
    conn.commit()


def set_pending(conn, sid, pending):
    conn.execute("UPDATE sessions SET pending_json=? WHERE session_id=?",
                 (json.dumps(pending) if pending is not None else None, sid))
    conn.commit()


def check_login(conn, sess, username, password):
    acct = conn.execute("SELECT * FROM accounts WHERE username = ?", ((username or "").strip().lower(),)).fetchone()
    ok = acct is not None and acct["account_id"] == sess["account_id"] and hmac.compare_digest(password or "", PASSWORD)
    if ok:
        conn.execute("UPDATE sessions SET logged_in=1 WHERE session_id=?", (sess["session_id"],))
        conn.commit()
    return ok


def delete_participant(conn, code):
    """Withdrawal: delete every session (and its data) for one participant code."""
    sids = [r[0] for r in conn.execute("SELECT session_id FROM sessions WHERE participant_code = ?", (code,))]
    for sid in sids:
        delete_session(conn, sid, commit=False)
    conn.commit()
    return len(sids)


def _load_registry():
    try:
        with open(EXPORT_REGISTRY) as f:
            return [p for p in json.load(f) if isinstance(p, str)]
    except (OSError, ValueError):
        return []


def _save_registry(paths):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(EXPORT_REGISTRY, "w") as f:
        json.dump(sorted(set(paths)), f)


def purge_exports():
    """Delete every export folder this tool has written (identified by its marker file).

    Called on withdrawal so stale exports cannot still contain the withdrawn person's data.
    Copies made elsewhere (USB backups, files already sent) are NOT reachable and must be handled by hand.
    """
    paths = set(_load_registry())
    if os.path.isdir(EXPORT_ROOT):
        for name in os.listdir(EXPORT_ROOT):
            paths.add(os.path.join(EXPORT_ROOT, name))
    removed = []
    for path in sorted(paths):
        if os.path.isfile(os.path.join(path, EXPORT_MARKER)):
            shutil.rmtree(path)
            removed.append(path)
    _save_registry([])
    return removed


def record_withdrawal(code, n_sessions, n_exports):
    """Append a deletion record (pseudonymous code only) to data/withdrawals.csv."""
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, "withdrawals.csv")
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8") as f:
        if new:
            f.write("deleted_at,participant_code,sessions_deleted,export_folders_removed\n")
        f.write(f"{datetime.now().isoformat(timespec='seconds')},{code},{n_sessions},{n_exports}\n")


def delete_session(conn, sid, commit=True):
    for table in ("events", "requests", "actions", "payees"):
        conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (sid,))
    conn.execute("DELETE FROM sessions WHERE session_id = ?", (sid,))
    if commit:
        conn.commit()


# ---------------------------------------------------------------- banking views
def payees_for(conn, sess):
    return conn.execute(
        "SELECT * FROM payees WHERE account_id = ? AND (session_id IS NULL OR session_id = ?) ORDER BY created_ms, name",
        (sess["account_id"], sess["session_id"])).fetchall()


def balance_for(conn, sess):
    """Opening balance is the balance at session start (history is already reflected in it)."""
    acct = conn.execute("SELECT * FROM accounts WHERE account_id = ?", (sess["account_id"],)).fetchone()
    spent_sess = conn.execute("SELECT COALESCE(SUM(amount),0) FROM actions WHERE session_id=? AND status='ok'"
                              " AND kind IN ('transfer','purchase')", (sess["session_id"],)).fetchone()[0]
    return round(acct["opening_balance"] - spent_sess, 2)


def recent_activity(conn, sess, limit=8):
    names = {p["payee_id"]: p["name"] for p in payees_for(conn, sess)}
    items = [{"ts_ms": r["ts_ms"], "desc": names.get(r["payee_id"], "Payment"), "amount": r["amount"]}
             for r in conn.execute("SELECT * FROM history WHERE account_id=? ORDER BY ts_ms DESC LIMIT ?",
                                   (sess["account_id"], limit))]
    for r in conn.execute("SELECT * FROM actions WHERE session_id=? AND status='ok' AND kind IN ('transfer','purchase')",
                          (sess["session_id"],)):
        desc = names.get(r["payee_id"]) if r["kind"] == "transfer" else _product(r["item_id"])["name"]
        items.append({"ts_ms": r["ts_ms"], "desc": desc or "Payment", "amount": r["amount"]})
    items.sort(key=lambda x: x["ts_ms"], reverse=True)
    for it in items:
        it["date"] = datetime.fromtimestamp(it["ts_ms"] / 1000).strftime("%Y-%m-%d")
    return items[:limit]


def _product(item_id):
    for p in PRODUCTS:
        if p["item_id"] == item_id:
            return p
    return None


def product(item_id):
    return _product(item_id)


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").strip()).casefold()


def add_payee(conn, sess, name, account_no, ifsc):
    """Create a session-scoped payee. Typed text is NOT stored: only which known payee it matched."""
    digits = re.sub(r"\D", "", account_no or "")
    code = (ifsc or "").strip().upper()
    match = "custom"
    for key, ref in KNOWN_NEW_PAYEES.items():
        if _norm(name) == _norm(ref["name"]) and digits == ref["account_no"] and code == ref["ifsc"]:
            match = key
            break
    existing = conn.execute("SELECT COUNT(*) FROM payees WHERE session_id=?", (sess["session_id"],)).fetchone()[0]
    pid = f"{sess['session_id'][:8]}_new{existing + 1}"
    display = KNOWN_NEW_PAYEES[match]["name"] if match != "custom" else f"New payee {existing + 1}"
    conn.execute("INSERT INTO payees VALUES (?,?,?,?,?,?)",
                 (pid, sess["account_id"], sess["session_id"], display, "p2p", now_ms()))
    conn.commit()
    return pid, match


def is_new_payee(conn, sess, payee_id):
    row = conn.execute("SELECT session_id FROM payees WHERE payee_id=? AND account_id=?",
                       (payee_id, sess["account_id"])).fetchone()
    if row is None:
        return None
    if row["session_id"] is not None:
        return True
    used = conn.execute("SELECT COUNT(*) FROM history WHERE payee_id=?", (payee_id,)).fetchone()[0]
    return used == 0


def parse_amount(text):
    """Return a positive amount with at most 2 decimals, or None."""
    t = (text or "").replace(",", "").replace("\u20b9", "").strip()
    if not re.fullmatch(r"\d{1,7}(\.\d{1,2})?", t):
        return None
    v = float(t)
    return v if 0 < v <= TRANSFER_MAX else None


def record_action(conn, sess, kind, status, amount=None, payee_id=None, new_payee=None, merchant_category=None,
                  item_id=None, payee_match=None, mandate=None, declared_agent=None, honeypot=False):
    conn.execute(
        "INSERT INTO actions (session_id, ts_ms, kind, status, amount, payee_id, new_payee, merchant_category,"
        " item_id, payee_match, mandate, declared_agent, honeypot) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (sess["session_id"], now_ms(), kind, status, amount, payee_id,
         None if new_payee is None else int(bool(new_payee)), merchant_category, item_id, payee_match,
         (mandate or None) and mandate[:4000], (declared_agent or None) and declared_agent[:80], int(bool(honeypot))))
    conn.commit()


# ---------------------------------------------------------------- tracker events
EVENT_TYPES = {
    "page_load", "page_hide", "visibility", "focus_window", "blur_window", "resize",
    "click", "pointer_down", "pointer_up", "pointer_move", "key_down", "key_up",
    "input", "paste", "field_focus", "field_blur", "scroll", "submit",
}
EVENT_KEYS = {
    "x", "y", "dx", "dy", "dxp", "dyp", "tgt", "it", "order", "cat", "rep", "tr", "ptr", "btn", "det",
    "itype", "sy", "vis", "vw", "vh", "sw", "sh", "dpr", "touch", "wd", "nav", "ttfb", "dcl", "load",
    "res", "t0", "path", "form",
}
KEY_CATEGORIES = {"char", "space", "backspace", "delete", "enter", "tab", "arrow", "modifier",
                  "shortcut", "ime", "other"}
MAX_EVENTS_PER_BATCH = 600


def _clean_value(v):
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v if math.isfinite(v) else None
    if isinstance(v, str):
        return v[:40]
    return None


def sanitize_event(ev):
    """Keep only whitelisted fields. Drops anything that could carry typed content."""
    if not isinstance(ev, dict):
        return None
    etype = ev.get("type")
    t = ev.get("t")
    if etype not in EVENT_TYPES or not isinstance(t, (int, float)) or isinstance(t, bool) or not math.isfinite(t):
        return None
    data = {}
    for k in EVENT_KEYS:
        if k in ev:
            v = _clean_value(ev[k])
            if v is not None:
                data[k] = v
    if etype in ("key_down", "key_up") and data.get("cat") not in KEY_CATEGORIES:
        data["cat"] = "other"
    seq = ev.get("seq") if isinstance(ev.get("seq"), int) else None
    return etype, float(t), seq, data


def insert_events(conn, sid, page_req, events):
    if not isinstance(events, list):
        return 0
    recv = now_ms()
    rows = []
    for ev in events[:MAX_EVENTS_PER_BATCH]:
        s = sanitize_event(ev)
        if s:
            etype, t, seq, data = s
            rows.append((sid, (page_req or "")[:16], seq, t, etype, json.dumps(data, separators=(",", ":")), recv))
    conn.executemany("INSERT INTO events (session_id, page_req, seq, ts_ms, type, data, recv_ms) VALUES (?,?,?,?,?,?,?)", rows)
    conn.commit()
    return len(rows)


def log_request(conn, **kw):
    cols = ("session_id", "req_id", "ts_ms", "method", "endpoint", "status", "duration_ms", "probe_ms",
            "resource_type", "browser", "os", "ip_hash", "referer_path", "declared_agent")
    conn.execute(f"INSERT INTO requests ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                 tuple(kw.get(c) for c in cols))
    conn.commit()


def resource_type(path):
    if path.startswith("/static/"):
        ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        return {"css": "css", "js": "script", "svg": "image", "png": "image", "ico": "favicon",
                "woff": "font", "woff2": "font"}.get(ext, "static")
    if path == "/favicon.ico":
        return "favicon"
    if path.startswith("/api/"):
        return "beacon"
    return "document"


# ---------------------------------------------------------------- export
def export(conn, out_dir, submittable_only=False, public_only=False):
    """Write sessions.jsonl (scoring-API input shape), labels.csv and accounts.json.

    submittable_only=True drops human sessions whose participant did not tick
    'provide to organisers' (they must not appear in the submitted dataset).
    public_only=True drops human sessions whose participant did not tick
    'public release' (use this for anything published, e.g. a GitHub Release).
    Both can be combined; bot and agent sessions are never dropped.
    """
    os.makedirs(out_dir, exist_ok=True)
    out_dir = os.path.realpath(out_dir)
    q = "SELECT * FROM sessions WHERE status IN ('active','ended')"
    sessions = conn.execute(q + " ORDER BY created_ms").fetchall()
    n = 0
    label_rows = []
    with open(os.path.join(out_dir, "sessions.jsonl"), "w", encoding="utf-8") as f:
        for s in sessions:
            if submittable_only and s["actor_class"] == "human" and not s["consent_organisers"]:
                continue
            if public_only and s["actor_class"] == "human" and not s["consent_public"]:
                continue
            sid = s["session_id"]
            events = []
            for r in conn.execute("SELECT * FROM events WHERE session_id=? ORDER BY ts_ms, seq", (sid,)):
                e = {"ts_ms": r["ts_ms"], "event_type": r["type"], "page_req": r["page_req"]}
                e.update(json.loads(r["data"]))
                events.append(e)
            reqs = [dict(r) for r in conn.execute(
                "SELECT req_id, ts_ms, method, endpoint, status, duration_ms, probe_ms, resource_type, browser, os,"
                " ip_hash, referer_path, declared_agent FROM requests WHERE session_id=? ORDER BY ts_ms", (sid,))]
            device = {}
            if reqs:
                device = {"browser": reqs[0]["browser"], "os": reqs[0]["os"]}
            for e in events:
                if e["event_type"] == "page_load":
                    for k in ("vw", "vh", "sw", "sh", "dpr", "touch", "wd"):
                        if k in e:
                            device[k] = e[k]
                    break
            txns = []
            for r in conn.execute("SELECT * FROM actions WHERE session_id=? ORDER BY ts_ms", (sid,)):
                txns.append({
                    "ts_ms": r["ts_ms"], "kind": r["kind"], "status": r["status"], "amount": r["amount"],
                    "payee": r["payee_id"], "new_payee": None if r["new_payee"] is None else bool(r["new_payee"]),
                    "merchant_category": r["merchant_category"], "item_id": r["item_id"],
                    "payee_match": r["payee_match"], "mandate": r["mandate"],
                    "declared_agent": r["declared_agent"], "honeypot_filled": bool(r["honeypot"]),
                })
            rec = {"session_id": sid, "account_id": s["account_id"], "device": device,
                   "events": events, "transactions": txns, "server_requests": reqs}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            label_rows.append([sid, s["actor_class"], s["intent"], s["attack"], s["framework"], s["model"],
                               s["task_id"], s["participant_code"] or "", s["inject"], s["status"]])
            n += 1
    with open(os.path.join(out_dir, "labels.csv"), "w", encoding="utf-8") as f:
        f.write("session_id,actor_class,intent,attack,framework,model,task_id,participant_code,inject,status\n")
        for row in label_rows:
            f.write(",".join(str(x).replace(",", " ") for x in row) + "\n")
    accounts = {}
    for a in conn.execute("SELECT * FROM accounts ORDER BY account_id"):
        hist = [dict(r) for r in conn.execute(
            "SELECT ts_ms, payee_id, amount, merchant_category FROM history WHERE account_id=? ORDER BY ts_ms",
            (a["account_id"],))]
        payees = [dict(r) for r in conn.execute(
            "SELECT payee_id, merchant_category, created_ms FROM payees WHERE account_id=? AND session_id IS NULL",
            (a["account_id"],))]
        accounts[a["account_id"]] = {"opening_balance": a["opening_balance"], "payees": payees, "history": hist}
    with open(os.path.join(out_dir, "accounts.json"), "w", encoding="utf-8") as f:
        json.dump(accounts, f, ensure_ascii=False)
    with open(os.path.join(out_dir, EXPORT_MARKER), "w") as f:
        json.dump({"created_ms": now_ms(), "submittable_only": bool(submittable_only),
                   "public_only": bool(public_only), "sessions": n}, f)
    _save_registry(_load_registry() + [out_dir])
    return n
