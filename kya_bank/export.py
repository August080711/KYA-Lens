"""Export collected sessions.

    python export.py                 # everything, for your own analysis  -> data/exports/all/
    python export.py --submittable   # for the organisers: drops human sessions without
                                     # the 'provide to organisers' consent  -> data/exports/submittable/
    python export.py --public        # for publishing (e.g. a GitHub Release): drops human sessions
                                     # without the 'public release' consent -> data/exports/public/

Exports stay inside data/ (git-ignored). A participant withdrawal deletes every export folder
written by this script, so always re-export after a withdrawal.
"""
import argparse
import os
import sys

import kya_core as core

parser = argparse.ArgumentParser(description="Export KYA Demo Bank sessions")
parser.add_argument("--out", default=None,
                    help="output folder (default: data/exports/all, submittable, public or public_submittable)")
parser.add_argument("--submittable", action="store_true",
                    help="only sessions that may be given to the organisers")
parser.add_argument("--public", action="store_true",
                    help="only sessions that may be published (human sessions need the 'public release' consent)")
parser.add_argument("--allow-outside", action="store_true",
                    help="allow an output folder outside data/ (it may then be committed to git by mistake)")
args = parser.parse_args()

if args.public and args.submittable:
    default_name = "public_submittable"
elif args.public:
    default_name = "public"
elif args.submittable:
    default_name = "submittable"
else:
    default_name = "all"
out = args.out or os.path.join(core.EXPORT_ROOT, default_name)
real, root = os.path.realpath(out), os.path.realpath(core.DATA_DIR)
if not (real == root or real.startswith(root + os.sep)) and not args.allow_outside:
    sys.exit(f"Refusing to export outside {root} (git-ignored). Use the default, or pass --allow-outside.")

conn = core.connect()
core.init_db(conn)
n = core.export(conn, out, submittable_only=args.submittable, public_only=args.public)
print(f"Exported {n} session(s) to {real} (sessions.jsonl, labels.csv, accounts.json)")
if args.public:
    print("Publish this folder as a separate zip (e.g. a GitHub Release asset), never as files committed to git.")
