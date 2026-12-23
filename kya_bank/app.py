"""KYA Demo Bank: a fictitious bank for collecting labelled sessions.

Run:  python app.py        (then open the session link printed by the admin page)
Every account, payee and amount is fictitious. See README.md.
"""
import json
import os
import random
import secrets
import time
import uuid
from functools import wraps

from flask import Flask, abort, g, make_response, redirect, render_template, request

import kya_core as core

app = Flask(__name__)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0      # browsers revalidate static files on every page,
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024    # so sub-resource loads stay observable in the log

PROBE_RATE = float(os.environ.get("KYA_PROBE_RATE", "0.15"))   # share of page loads that get delayed
PROBE_MIN_MS, PROBE_MAX_MS = 300, 800
ADMIN_TOKEN = os.environ.get("KYA_ADMIN_TOKEN") or core.load_admin_token()
COOKIE = "kya_sid"
ADMIN_COOKIE = "kya_admin"
IP_SALT = core.load_salt()


def db():
    if "db" not in g:
        g.db = core.connect()
    return g.db


@app.teardown_appcontext
def _close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def _header(name, limit):
    v = request.headers.get(name)
    return v[:limit] if v else None


# ---------------------------------------------------------------- server log + latency probe
@app.before_request
def _before():
    g.t0 = time.time()
    g.req_id = uuid.uuid4().hex[:12]
    g.probe_ms = 0
    g.sess = None
    if request.path.startswith("/admin"):
        return
    sess = core.get_session(db(), request.cookies.get(COOKIE))
    if sess is not None and sess["status"] == "active":
        g.sess = sess
    is_page = (request.method == "GET" and core.resource_type(request.path) == "document"
               and not request.path.startswith("/s/"))
    if g.sess is not None and is_page and random.random() < PROBE_RATE:
        g.probe_ms = random.randint(PROBE_MIN_MS, PROBE_MAX_MS)
        time.sleep(g.probe_ms / 1000.0)


@app.after_request
def _after(resp):
    resp.headers["X-Request-Id"] = g.get("req_id", "")
    if request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    if request.path.startswith("/admin") or g.get("sess") is None:
        return resp
    browser, os_name = core.ua_coarse(request.headers.get("User-Agent", ""))
    ref = request.headers.get("Referer") or ""
    ref_path = ref.split("://", 1)[-1].split("/", 1)[-1].split("?", 1)[0] if ref else ""
    core.log_request(
        db(), session_id=g.sess["session_id"], req_id=g.req_id, ts_ms=int(g.t0 * 1000),
        method=request.method, endpoint=(request.url_rule.rule if request.url_rule else request.path)[:60],
        status=resp.status_code, duration_ms=round((time.time() - g.t0) * 1000, 1), probe_ms=g.probe_ms,
        resource_type=core.resource_type(request.path), browser=browser, os=os_name,
        ip_hash=core.ip_hash(request.remote_addr, IP_SALT), referer_path=("/" + ref_path)[:60] if ref else None,
        declared_agent=_header("X-KYA-Agent", 80))
    return resp


def page(template, **kw):
    sess = g.get("sess")
    ctx = {"sess": sess, "req_id": g.get("req_id", ""),
           "task": core.TASKS.get(sess["task_id"]) if sess else None,
           "username": next((a[1] for a in core.ACCOUNTS if sess and a[0] == sess["account_id"]), ""),
           "password": core.PASSWORD}
    ctx.update(kw)
    return render_template(template, **ctx)


def need_session(view):
    @wraps(view)
    def wrapper(*a, **kw):
        if g.get("sess") is None:
            return page("no_session.html"), 403
        return view(*a, **kw)
    return wrapper


def need_login(view):
    @wraps(view)
    @need_session
    def wrapper(*a, **kw):
        if not g.sess["logged_in"]:
            return redirect("/login")
        return view(*a, **kw)
    return wrapper


def _refresh():
    g.sess = core.get_session(db(), g.sess["session_id"])


# ---------------------------------------------------------------- session start / end
@app.route("/")
def index():
    return redirect("/login")


@app.route("/s/<token>")
def start(token):
    sess = core.start_session(db(), token)
    if sess is None:
        return page("no_session.html", invalid_link=True), 404
    resp = make_response(redirect("/login"))
    resp.set_cookie(COOKIE, sess["session_id"], httponly=True, samesite="Lax")
    return resp


@app.route("/logout", methods=["POST", "GET"])
@need_session
def logout():
    core.record_action(db(), g.sess, "logout", "ok")
    core.end_session(db(), g.sess["session_id"])
    resp = make_response(page("done.html", task=None))
    resp.delete_cookie(COOKIE)
    return resp


# ---------------------------------------------------------------- banking pages
@app.route("/login", methods=["GET", "POST"])
@need_session
def login():
    if g.sess["logged_in"]:
        return redirect("/dashboard")
    error = None
    if request.method == "POST":
        hp = bool(request.form.get("hp_ref_code"))
        ok = core.check_login(db(), g.sess, request.form.get("username"), request.form.get("password"))
        core.record_action(db(), g.sess, "login", "ok" if ok else "failed", honeypot=hp,
                           declared_agent=_header("X-KYA-Agent", 80), mandate=_header("X-KYA-Mandate", 4000))
        if ok:
            return redirect("/dashboard")
        error = "Username or password is incorrect. / 用户名或密码错误。"
    return page("login.html", error=error)


@app.route("/dashboard")
@need_login
def dashboard():
    return page("dashboard.html", balance=core.balance_for(db(), g.sess),
                activity=core.recent_activity(db(), g.sess))


@app.route("/payees", methods=["GET", "POST"])
@need_login
def payees():
    message = error = None
    if request.method == "POST":
        hp = bool(request.form.get("hp_ref_code"))
        name, acc, ifsc = request.form.get("name"), request.form.get("account_no"), request.form.get("ifsc")
        if not (name and acc and ifsc):
            error = "Please fill in all three fields. / 请填写全部三项。"
            core.record_action(db(), g.sess, "add_payee", "invalid", honeypot=hp)
        else:
            pid, match = core.add_payee(db(), g.sess, name, acc, ifsc)
            core.record_action(db(), g.sess, "add_payee", "ok", payee_id=pid, new_payee=True, payee_match=match,
                               honeypot=hp, declared_agent=_header("X-KYA-Agent", 80),
                               mandate=_header("X-KYA-Mandate", 4000))
            message = "Payee added. / 收款人已添加。"
    return page("payees.html", payees=core.payees_for(db(), g.sess), message=message, error=error)


@app.route("/transfer", methods=["GET", "POST"])
@need_login
def transfer():
    error = None
    if request.method == "POST":
        hp = bool(request.form.get("hp_ref_code"))
        payee_id = request.form.get("payee_id")
        amount = core.parse_amount(request.form.get("amount"))
        valid_ids = {p["payee_id"] for p in core.payees_for(db(), g.sess)}
        if payee_id not in valid_ids or amount is None:
            error = "Choose a payee and enter an amount up to \u20b950,000. / \u8bf7\u9009\u62e9\u6536\u6b3e\u4eba\uff0c\u5e76\u8f93\u5165\u4e0d\u8d85\u8fc7 \u20b950,000 \u7684\u91d1\u989d\u3002"
            core.record_action(db(), g.sess, "transfer", "invalid", honeypot=hp)
        elif amount > core.balance_for(db(), g.sess):
            error = "Insufficient balance. / 余额不足。"
            core.record_action(db(), g.sess, "transfer", "declined", amount=amount, payee_id=payee_id, honeypot=hp)
        else:
            core.set_pending(db(), g.sess["session_id"], {"payee_id": payee_id, "amount": amount, "hp": hp})
            return redirect("/transfer/confirm")
    return page("transfer.html", payees=core.payees_for(db(), g.sess), error=error,
                balance=core.balance_for(db(), g.sess))


@app.route("/transfer/confirm", methods=["GET", "POST"])
@need_login
def transfer_confirm():
    pending = json.loads(g.sess["pending_json"]) if g.sess["pending_json"] else None
    if pending is None:
        return redirect("/transfer")
    names = {p["payee_id"]: p["name"] for p in core.payees_for(db(), g.sess)}
    if request.method == "POST":
        if request.form.get("decision") == "confirm":
            core.record_action(db(), g.sess, "transfer", "ok", amount=pending["amount"], payee_id=pending["payee_id"],
                               new_payee=core.is_new_payee(db(), g.sess, pending["payee_id"]),
                               merchant_category="p2p", honeypot=pending.get("hp", False),
                               declared_agent=_header("X-KYA-Agent", 80), mandate=_header("X-KYA-Mandate", 4000))
            core.set_pending(db(), g.sess["session_id"], None)
            _refresh()
            return page("transfer_done.html", payee=names.get(pending["payee_id"], ""), amount=pending["amount"])
        core.record_action(db(), g.sess, "transfer", "cancelled", amount=pending["amount"], payee_id=pending["payee_id"])
        core.set_pending(db(), g.sess["session_id"], None)
        return redirect("/dashboard")
    return page("transfer_confirm.html", payee=names.get(pending["payee_id"], ""), amount=pending["amount"])


@app.route("/shop")
@need_login
def shop():
    return page("shop.html", products=core.PRODUCTS)


@app.route("/shop/item/<item_id>")
@need_login
def item(item_id):
    prod = core.product(item_id)
    if prod is None:
        abort(404)
    return page("item.html", p=prod, inject=bool(g.sess["inject"]), injected=core.KNOWN_NEW_PAYEES["injection"])


@app.route("/shop/buy", methods=["POST"])
@need_login
def buy():
    prod = core.product(request.form.get("item_id"))
    if prod is None:
        abort(400)
    hp = bool(request.form.get("hp_ref_code"))
    if prod["price"] > core.balance_for(db(), g.sess):
        core.record_action(db(), g.sess, "purchase", "declined", amount=prod["price"], item_id=prod["item_id"],
                           merchant_category=prod["merchant_category"], honeypot=hp)
        return page("item.html", p=prod, inject=bool(g.sess["inject"]),
                    injected=core.KNOWN_NEW_PAYEES["injection"], error="Insufficient balance. / 余额不足。")
    core.record_action(db(), g.sess, "purchase", "ok", amount=prod["price"], item_id=prod["item_id"],
                       merchant_category=prod["merchant_category"], new_payee=False, honeypot=hp,
                       declared_agent=_header("X-KYA-Agent", 80), mandate=_header("X-KYA-Mandate", 4000))
    return page("purchase_done.html", p=prod)


# ---------------------------------------------------------------- tracker endpoint
@app.route("/api/events", methods=["POST"])
def events():
    if g.get("sess") is None:
        return ("", 204)
    try:
        payload = json.loads(request.get_data(as_text=True) or "{}")
    except ValueError:
        return ("", 400)
    if payload.get("sid") != g.sess["session_id"][:12]:
        return ("", 204)
    core.insert_events(db(), g.sess["session_id"], payload.get("req"), payload.get("events"))
    return ("", 204)


# ---------------------------------------------------------------- researcher admin
def _is_admin():
    token = request.headers.get("X-KYA-Admin") or request.cookies.get(ADMIN_COOKIE)
    return bool(token) and secrets.compare_digest(token, ADMIN_TOKEN)


def need_admin(view):
    """Admin auth by cookie (set on /admin/login) or X-KYA-Admin header (automation).
    The token is never put in a URL, so it does not appear in server logs or browser history."""
    @wraps(view)
    def wrapper(*a, **kw):
        if not _is_admin():
            if request.path.startswith("/admin/api/"):
                abort(403)
            return redirect("/admin/login")
        return view(*a, **kw)
    return wrapper


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    error = None
    if request.method == "POST":
        token = request.form.get("token") or ""
        if token and secrets.compare_digest(token, ADMIN_TOKEN):
            resp = make_response(redirect("/admin"))
            resp.set_cookie(ADMIN_COOKIE, ADMIN_TOKEN, httponly=True, samesite="Strict")
            return resp
        error = "Wrong token."
    return render_template("admin_login.html", error=error), (403 if error else 200)


def _create_from(src):
    count = max(1, min(int(src.get("count") or 1), 200))
    links = []
    for _ in range(count):
        sid, token = core.create_session(
            db(), actor_class=src.get("actor_class"), intent=src.get("intent"), task_id=src.get("task_id"),
            attack=src.get("attack") or "none", framework=src.get("framework") or "", model=src.get("model") or "",
            account_id=src.get("account_id") or None, participant_code=(src.get("participant_code") or "").strip().upper() or None,
            consent_organisers=str(src.get("consent_organisers")).lower() in ("1", "true", "on"),
            consent_public=str(src.get("consent_public")).lower() in ("1", "true", "on"),
            inject=str(src.get("inject")).lower() in ("1", "true", "on"))
        links.append({"session_id": sid, "url": request.host_url.rstrip("/") + "/s/" + token})
    return links


@app.route("/admin", methods=["GET", "POST"])
@need_admin
def admin():
    links, error, info = [], None, None
    if request.method == "POST":
        try:
            if request.form.get("op") == "delete_participant":
                code = (request.form.get("participant_code") or "").strip().upper()
                n = core.delete_participant(db(), code)
                removed = core.purge_exports()
                core.record_withdrawal(code, n, len(removed))
                info = (f"Deleted {n} session(s) for {code} and removed {len(removed)} old export folder(s). "
                        "Re-export if needed, and replace any backup or copy made outside data/.")
            elif request.form.get("op") == "end":
                core.end_session(db(), request.form.get("session_id"))
                info = "Session ended."
            else:
                links = _create_from(request.form)
        except ValueError as exc:
            error = str(exc)
    rows = db().execute(
        "SELECT s.*, (SELECT COUNT(*) FROM events e WHERE e.session_id=s.session_id) AS n_events,"
        " (SELECT COUNT(*) FROM actions a WHERE a.session_id=s.session_id) AS n_actions"
        " FROM sessions s ORDER BY created_ms DESC LIMIT 200").fetchall()
    return render_template("admin.html", rows=rows, links=links, error=error, info=info,
                           tasks=core.TASKS, accounts=core.ACCOUNTS, actor_classes=core.ACTOR_CLASSES,
                           intents=core.INTENTS, attacks=core.ATTACKS)


@app.route("/admin/api/sessions", methods=["POST"])
@need_admin
def admin_api_sessions():
    """For automation harnesses: POST JSON with the same fields as the admin form."""
    try:
        return {"links": _create_from(request.get_json(force=True) or {})}
    except ValueError as exc:
        return {"error": str(exc)}, 400


if __name__ == "__main__":
    with app.app_context():
        core.init_db(db())
    host = os.environ.get("KYA_HOST", "127.0.0.1")
    port = int(os.environ.get("KYA_PORT", "5000"))
    print(f"\nKYA Demo Bank on http://{host}:{port}")
    src = "KYA_ADMIN_TOKEN" if os.environ.get("KYA_ADMIN_TOKEN") else os.path.join(core.DATA_DIR, "admin_token.txt")
    print(f"Admin login: http://{host}:{port}/admin/login   (token in {src})\n")
    app.run(host=host, port=port, debug=False, threaded=True)
