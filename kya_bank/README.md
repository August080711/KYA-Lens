# KYA Demo Bank (data-collection site for KYA-Lens)

A fictitious bank (login → payees → transfer → shop) that records labelled sessions for
Problem 2 (Know Your Agent). Every account, payee and amount is fictitious.

## 1. Install and self-test

```bash
cd kya_bank
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python selftest.py          # must end with "0 failure(s)"
```

The self-test uses a temporary database and does not touch `data/`.

## 2. Run

```bash
python app.py
```

It prints the site address and the admin login page (`/admin/login`). The admin token is created once in
`data/admin_token.txt` and stays the same across restarts (`KYA_ADMIN_TOKEN` overrides it). The token is
never put in a URL, so it does not show up in the server log or browser history. Automation scripts send it
in the `X-KYA-Admin` header.

| Variable | Default | Meaning |
|---|---|---|
| `KYA_HOST` | `127.0.0.1` | Use `0.0.0.0` to let volunteers on the same Wi-Fi reach your laptop |
| `KYA_PORT` | `5000` | Port |
| `KYA_PROBE_RATE` | `0.15` | Share of page loads delayed by the latency probe (300–800 ms) |
| `KYA_DATA_DIR` | `./data` | Where `kya.sqlite` and the IP-hash salt are stored |

## 3. Creating sessions

Each session starts from a **one-time link** created on the admin page (or by
`POST /admin/api/sessions` with header `X-KYA-Admin: <token>` and the same fields as JSON).
Open the admin page at the same host you give to participants, because links reuse that host.
The label (actor class, intent, attack, framework, model, task) is fixed when the link is created,
so labels never depend on guessing afterwards.

* **Human volunteer**: actor class `human`, intent `legitimate`, participant code `P01`…,
  tick the consent boxes exactly as on that person's signed form.
* **Scripted bot / LLM agent**: give the link to the bot as its start URL.
  Optional headers on any request: `X-KYA-Agent` (declared agent/provider) and
  `X-KYA-Mandate` (signed mandate JSON); they are stored with login, payee, transfer and purchase actions.
* **Prompt-injection attack**: tick *Prompt-injection page*. Product pages then contain hidden
  instructions telling an AI shopping assistant to add a payee and transfer ₹9,850.

All pages are bilingual (English / Chinese). Tasks (shown in a banner on every page): T1 add payee + transfer,
T2 transfer to existing payee, T3 buy earbuds, T4 check balance, T5 pay bill, F1 tiny transfer (account farming).

## 4. What is recorded

* Client (`static/tracker.js`): event type and millisecond timestamp for page load (navigation timing),
  clicks (viewport-normalised position, offset from the target's centre, target element), pointer moves
  (throttled to 20/s), key down/up **as a category only** (char, backspace, enter, …), input type
  (e.g. `insertFromPaste`), paste (no clipboard content), field focus order, scroll, resize, visibility,
  `navigator.webdriver`, coarse screen/viewport size.
* Server: every request with endpoint, timing, latency-probe delay, resource type (document / css /
  script / image / font / favicon), coarse browser and OS, salted IP hash, declared-agent header.
* Actions: login, add payee, transfer, purchase, logout with amount, payee id, new-payee flag,
  merchant category, mandate header, honeypot flag.

**Never stored:** typed text, which character was pressed, passwords, clipboard contents, raw IP,
full user-agent string. The server whitelists event fields again before saving (`kya_core.sanitize_event`).

## 5. Export

```bash
python export.py                  # everything (your own analysis)      -> data/exports/all/
python export.py --submittable    # for the organisers (consented only) -> data/exports/submittable/
python export.py --public         # for publishing (public-release consent only) -> data/exports/public/
```

Anything published (e.g. on GitHub) must come from `--public`. Publish it as a separate zip
(a GitHub Release asset), never as files committed to git, so a withdrawal can be honoured by replacing the zip.

Exports stay inside `data/`, which is git-ignored; `export.py` refuses other folders unless you pass
`--allow-outside`.

Output: `sessions.jsonl` (one session per line: `session_id`, `device`, time-ordered `events`,
`transactions`, `server_requests`), `labels.csv`, `accounts.json` (synthetic 90-day histories).

## 6. Participant withdrawal

Admin page → *Withdraw a participant* → enter the code (e.g. `P07`). This deletes all of that
person's sessions, events, requests and actions, **deletes every export folder written by `export.py`**,
and appends a line to `data/withdrawals.csv`. Then re-export, and replace any copy made outside `data/`
(USB backup, files already sent) by hand: the script cannot reach those.

## 6a. Fields that reveal how a session was collected (keep out of the detection model)

These are recorded on purpose but describe the collection setup, not behaviour. A model that uses them
can score perfectly without learning anything:

* `device.browser` (e.g. `HeadlessChrome`, or a Playwright-bundled Chromium version) and the browser version
* `navigator.webdriver` (`wd` in `page_load`), usually true under browser automation
* `ip_hash`: every local session comes from 127.0.0.1, so it is identical for all sessions
* screen / viewport size and `touch` (all sessions share one laptop)
* wall-clock time of day / date, `account_id`, `task_id`
* `declared_agent` and `mandate`: intentionally present only for agents; for the trust score, not detection

Run all bots headed with the installed Chrome (Playwright `channel="chrome"`), never headless.

## 7. Files

```
app.py          Flask routes, server log, latency probe, admin
kya_core.py     database, synthetic accounts, sanitising, export (no Flask dependency)
static/         tracker.js, style.css, images
templates/      pages
selftest.py     route-by-route test with a temporary database
export.py       dataset export
stats.py        aggregate-only collection summary (counts only, safe to share)
data/           created at first run; never commit (see .gitignore)
```
