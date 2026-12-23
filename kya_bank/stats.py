"""Aggregate-only collection summary (safe to share: no events, no coordinates, no names).

    python stats.py      -> prints and writes C:\\kya\\stats_output.txt
Reads data/kya.sqlite read-only. Prints one line per session with counts only.
"""
import os
import sqlite3
import sys

import kya_core as core

OUT = os.path.join(os.path.dirname(core.BASE_DIR), "stats_output.txt")
lines = []


def out(s=""):
    lines.append(s)


if not os.path.isfile(core.DB_PATH):
    out("No database yet (data/kya.sqlite not found).")
else:
    con = sqlite3.connect("file:" + core.DB_PATH.replace("\\", "/") + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute("""
        SELECT s.session_id, s.participant_code, s.task_id, s.status, s.actor_class, s.framework,
               s.consent_organisers, s.consent_public, s.inject,
               (SELECT COUNT(*) FROM events e WHERE e.session_id = s.session_id) AS n_events,
               (SELECT COUNT(*) FROM actions a WHERE a.session_id = s.session_id) AS n_actions,
               (SELECT COUNT(*) FROM actions a WHERE a.session_id = s.session_id AND a.status = 'ok'
                        AND a.kind IN ('transfer', 'purchase')) AS n_done,
               (SELECT MIN(ts_ms) FROM events e WHERE e.session_id = s.session_id) AS t0,
               (SELECT MAX(ts_ms) FROM events e WHERE e.session_id = s.session_id) AS t1
        FROM sessions s ORDER BY s.created_ms""").fetchall()
    out("code  task  status   class      framework  c_org  c_pub  inject  events  actions  txn_ok  minutes")
    for r in rows:
        mins = "" if r["t0"] is None else f"{(r['t1'] - r['t0']) / 60000:.1f}"
        out(f"{(r['participant_code'] or '-'):<5} {r['task_id']:<5} {r['status']:<8} {r['actor_class']:<10} "
            f"{(r['framework'] or '-'):<10} {r['consent_organisers']:<6} {r['consent_public']:<6} {r['inject']:<7} "
            f"{r['n_events']:<7} {r['n_actions']:<8} {r['n_done']:<7} {mins}")
    out()
    out(f"sessions total: {len(rows)}")
    out(f"human sessions: {sum(r['actor_class'] == 'human' for r in rows)}")
    out(f"still active (should be 0 at end of day): {sum(r['status'] == 'active' for r in rows)}")
    out(f"not started (link never opened): {sum(r['status'] not in ('active', 'ended') for r in rows)}")
    out(f"humans submittable (organiser consent): "
        f"{sum(r['actor_class'] == 'human' and r['consent_organisers'] and r['status'] == 'ended' for r in rows)}")
    con.close()

text = "\n".join(lines)
print(text)
with open(OUT, "w", encoding="utf-8") as f:
    f.write(text + "\n")
print(f"\nSaved to {OUT}")
sys.exit(0)
