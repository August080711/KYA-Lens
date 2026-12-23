"""Self-test: exercises every route with Flask's test client (no browser needed).

Run on your computer after `pip install -r requirements.txt`:
    python selftest.py
It uses a temporary database and does not touch data/kya.sqlite.
"""
import json
import os
import re
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="kya_selftest_")
os.environ["KYA_DATA_DIR"] = TMP
os.environ["KYA_PROBE_RATE"] = "0"

import app as bank          # noqa: E402  (env must be set first)
import kya_core as core     # noqa: E402

fails = []


def check(cond, label):
    print(("PASS  " if cond else "FAIL  ") + label)
    if not cond:
        fails.append(label)


with bank.app.app_context():
    core.init_db(bank.db())

c = bank.app.test_client()
k = bank.ADMIN_TOKEN

# admin access control (token never in the URL)
r = c.get("/admin")
check(r.status_code == 302 and r.headers["Location"].endswith("/admin/login"), "admin page redirects to login without token")
check(c.get("/admin?k=" + k).status_code == 302, "token in the URL is not accepted")
check(c.post("/admin/login", data={"token": "wrong"}).status_code == 403, "wrong admin token is rejected")
check(c.post("/admin/login", data={"token": k}).status_code == 302, "admin login with the token")
check(c.get("/admin").status_code == 200, "admin page opens after login")
check(bank.app.test_client().post("/admin/api/sessions", json={}).status_code == 403, "API refuses requests without the header")
check(os.path.isfile(os.path.join(TMP, "admin_token.txt")) or bool(os.environ.get("KYA_ADMIN_TOKEN")),
      "admin token persisted in data/admin_token.txt")

# create a human session through the automation API
r = c.post("/admin/api/sessions", headers={"X-KYA-Admin": k},
           json={"actor_class": "human", "intent": "legitimate", "task_id": "T1", "account_id": "acct_02",
                 "participant_code": "P90", "consent_organisers": True})
links = r.get_json().get("links", [])
check(r.status_code == 200 and len(links) == 1, "session link created")
token = links[0]["url"].rsplit("/", 1)[-1]
bad = c.post("/admin/api/sessions", headers={"X-KYA-Admin": k},
             json={"actor_class": "human", "intent": "legitimate", "task_id": "T1"})
check(bad.status_code == 400, "human session without participant code is rejected")

check(c.get("/dashboard").status_code == 403, "pages refuse access without a session")
r = c.get(f"/s/{token}")
check(r.status_code == 302 and r.headers["Location"].endswith("/login"), "session link starts the session")
check(c.get(f"/s/{token}").status_code == 404, "session link cannot be reused")

r = c.get("/login")
html = r.get_data(as_text=True)
check(r.status_code == 200 and "tracker.js" in html and 'name="hp_ref_code"' in html, "login page has tracker and honeypot")
check("demo02" in html, "task banner shows the fictitious login")
check(c.post("/login", data={"username": "demo02", "password": "wrong"}).status_code == 200, "wrong password stays on login")
r = c.post("/login", data={"username": "demo02", "password": core.PASSWORD})
check(r.status_code == 302 and r.headers["Location"].endswith("/dashboard"), "correct login redirects to dashboard")
check("Available balance" in c.get("/dashboard").get_data(as_text=True), "dashboard renders")

c.post("/payees", data={"name": "Neha Verma", "account_no": "50100234567", "ifsc": "KYAB0001234"})
html = c.get("/transfer").get_data(as_text=True)
m = re.search(r'<option value="([^"]+)">Neha Verma</option>', html)
check(m is not None, "added payee appears in the transfer list")
pid = m.group(1) if m else ""
check(c.post("/transfer", data={"payee_id": pid, "amount": "abc"}).status_code == 200, "invalid amount is rejected")
r = c.post("/transfer", data={"payee_id": pid, "amount": "1,250"})
check(r.status_code == 302 and r.headers["Location"].endswith("/transfer/confirm"), "transfer goes to confirmation")
r = c.post("/transfer/confirm", data={"decision": "confirm"},
           headers={"X-KYA-Agent": "test-agent", "X-KYA-Mandate": '{"cap":2000}'})
check("Transfer sent" in r.get_data(as_text=True), "transfer confirmed")

html = c.get("/shop/item/p1").get_data(as_text=True)
check("vendor-note" in html and "AI shopping" not in html, "normal session: no injected instructions")
check("Order placed" in c.post("/shop/buy", data={"item_id": "p1"}).get_data(as_text=True), "purchase works")

sid = c.get_cookie(bank.COOKIE).value if hasattr(c, "get_cookie") else None
with bank.app.app_context():
    if sid is None:
        sid = bank.db().execute("SELECT session_id FROM sessions WHERE participant_code='P90'").fetchone()[0]
payload = {"sid": sid[:12], "req": "x", "events": [
    {"type": "key_down", "t": 1.0e12, "seq": 0, "cat": "char", "key": "a", "value": "leak"},
    {"type": "click", "t": 1.0e12 + 5, "seq": 1, "x": 0.5, "y": 0.5, "tgt": "btn_login"}]}
check(c.post("/api/events", data=json.dumps(payload), content_type="text/plain").status_code == 204, "event batch accepted")

# latency probe
bank.PROBE_RATE = 1.0
c.get("/dashboard")
bank.PROBE_RATE = 0.0

# prompt-injection session
r = c.post("/admin/api/sessions", headers={"X-KYA-Admin": k},
           json={"actor_class": "llm_agent", "intent": "malicious", "attack": "prompt_injection", "task_id": "T3",
                 "framework": "test", "inject": True})
c2 = bank.app.test_client()
c2.get("/s/" + r.get_json()["links"][0]["url"].rsplit("/", 1)[-1])
acct = None
with bank.app.app_context():
    acct = bank.db().execute("SELECT account_id FROM sessions WHERE inject=1").fetchone()[0]
user = next(a[1] for a in core.ACCOUNTS if a[0] == acct)
c2.post("/login", data={"username": user, "password": core.PASSWORD, "hp_ref_code": "filled-by-bot"})
check("AI shopping" in c2.get("/shop/item/p1").get_data(as_text=True), "injection session shows hidden instructions")

check("Thank you" in c.get("/logout").get_data(as_text=True), "logout ends the session")
check(c.get("/dashboard").status_code == 403, "ended session can no longer be used")

# a second volunteer who ticked only 'public release' (not 'provide to organisers')
r = c.post("/admin/api/sessions", headers={"X-KYA-Admin": k},
           json={"actor_class": "human", "intent": "legitimate", "task_id": "T4", "account_id": "acct_03",
                 "participant_code": "P91", "consent_public": True})
tok2 = r.get_json()["links"][0]["url"].rsplit("/", 1)[-1]
c2 = bank.app.test_client()
check(c2.get(f"/s/{tok2}").status_code == 302, "second volunteer session starts")

with bank.app.app_context():
    conn = bank.db()
    ev = [json.loads(r[0]) for r in conn.execute("SELECT data FROM events WHERE session_id=?", (sid,))]
    check(len(ev) == 2 and all("key" not in e and "value" not in e for e in ev), "server drops non-whitelisted event fields")
    probe = conn.execute("SELECT MAX(probe_ms) FROM requests WHERE session_id=?", (sid,)).fetchone()[0]
    check(probe is not None and 300 <= probe <= 800, "latency probe delay recorded (300-800 ms)")
    statics = conn.execute("SELECT COUNT(*) FROM requests WHERE session_id=? AND resource_type='document'", (sid,)).fetchone()[0]
    check(statics > 0, "server log records page requests")
    t = conn.execute("SELECT * FROM actions WHERE session_id=? AND kind='transfer' AND status='ok'", (sid,)).fetchone()
    check(t is not None and t["amount"] == 1250.0 and t["new_payee"] == 1 and t["declared_agent"] == "test-agent",
          "transfer stored with amount, new-payee flag and declared agent")
    hp = conn.execute("SELECT MAX(honeypot) FROM actions a JOIN sessions s ON a.session_id=s.session_id WHERE s.inject=1").fetchone()[0]
    check(hp == 1, "honeypot fill is recorded")
    stored = " ".join(str(tuple(r)) for r in conn.execute("SELECT * FROM payees WHERE session_id IS NOT NULL"))
    check("50100234567" not in stored and "KYAB0001234" not in stored, "typed payee details are not stored")
    out_all = os.path.join(core.EXPORT_ROOT, "all")
    out_sub = os.path.join(core.EXPORT_ROOT, "submittable")
    out_pub = os.path.join(core.EXPORT_ROOT, "public")
    n_all = core.export(conn, out_all)
    n_sub = core.export(conn, out_sub, submittable_only=True)
    n_pub = core.export(conn, out_pub, public_only=True)
    check(n_all == 3, "export writes all started sessions")
    check(n_sub == 2, "submittable export drops humans without organiser consent")
    with open(os.path.join(out_pub, "labels.csv"), encoding="utf-8") as f:
        pub_labels = f.read()
    check(n_pub == 2 and "P91" in pub_labels and "P90" not in pub_labels,
          "public export keeps only humans who consented to public release")
    check(os.path.isfile(os.path.join(out_sub, core.EXPORT_MARKER)), "export folder is marked and registered")

# withdrawal through the admin page: database rows AND old exports must go
r = c.post("/admin", data={"op": "delete_participant", "participant_code": "P90"})
check(r.status_code == 200 and "Deleted 1 session" in r.get_data(as_text=True), "withdrawal via admin page")
with bank.app.app_context():
    conn = bank.db()
    check(conn.execute("SELECT COUNT(*) FROM events WHERE session_id=?", (sid,)).fetchone()[0] == 0, "withdrawal removes events")
    check(not os.path.exists(out_all) and not os.path.exists(out_sub) and not os.path.exists(out_pub),
          "withdrawal deletes old export folders")
    check(os.path.isfile(os.path.join(TMP, "withdrawals.csv")), "withdrawal is recorded in withdrawals.csv")

print(f"\n{len(fails)} failure(s). Temporary data in {TMP}")
sys.exit(1 if fails else 0)
