"""mt ledger: where the forward ledgers live and whether they are healthy (rows, last entry, writable, backups)."""
import datetime as dt
import json
import os

from . import paths
from .core import emit

NAMES = ("forecast_ledger.jsonl", "screen_ledger.jsonl", "next_ledger.jsonl", "trials.jsonl")


def status():
    moved = paths.ensure_data_dir()
    d = paths.data_dir()
    files = []
    for n in NAMES:
        p = d / n
        row = {"file": n, "exists": p.is_file(), "rows": 0, "bad_rows": 0, "last": None, "bytes": 0}
        if p.is_file():
            row["bytes"] = p.stat().st_size
            for line in paths.read_text(p).splitlines():
                if not line.strip():
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    row["bad_rows"] += 1
                    continue
                row["rows"] += 1
                row["last"] = str(e.get("as_of") or e.get("date") or e.get("logged_utc") or row["last"] or "")[:19] or None
        files.append(row)
    return {"data_dir": str(d), "writable": os.access(d, os.W_OK), "migrated_from": moved, "files": files,
            "note": "Data lives outside the install folder, so updating or reinstalling Claude-Code never touches it."}


def run(a):
    out = status()

    def render(o):
        print(f"ledger dir {o['data_dir']}  writable={'yes' if o['writable'] else 'NO'}")
        for m in o["migrated_from"]:
            print(f"  copied from legacy location: {m}")
        for f in o["files"]:
            print(f"  {f['file']:<24} {f['rows']:>5} rows  last {f['last'] or '-':<20} {f['bad_rows']} unreadable" if f["exists"]
                  else f"  {f['file']:<24} not created yet")
        print(o["note"])
    out["retrieved_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    emit(a, out, render)


def register(sub):
    p = sub.add_parser("ledger", help="status of the forward ledgers (forecast/screen/trials): location, rows, last entry")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run)
