"""
approvals.py - where a person approves or rejects what the worker asked for.

Some actions spend money or change a commercial relationship (extra commission,
a field visit, a plan change, a direct contract). The worker can only ASK for
these. A person decides here.

    python -m src.approvals                       list what's waiting
    python -m src.approvals approve 3 --by Priya  approve request #3 (then it runs)
    python -m src.approvals reject 4 --by Priya --note "too costly"
"""

import argparse
import random
import sqlite3
from datetime import date

from src import store
from src.common import DB_PATH
from src.harness import Harness


def list_pending(conn):
    rows = conn.execute("SELECT * FROM approvals WHERE status = 'pending' ORDER BY id").fetchall()
    if not rows:
        print("Nothing waiting for approval.")
    for r in rows:
        print(f"#{r['id']:<3} {r['run_date']}  {r['target']:<5} {r['action_id']:<18} cause: {r['cause']} "
              f"({(r['confidence'] or 0):.0%})  why: {r['reason']}")


def decide(conn, approval_id, approve, by, note="", quiet=False):
    row = conn.execute("SELECT * FROM approvals WHERE id = ? AND status = 'pending'", (approval_id,)).fetchone()
    if not row:
        raise SystemExit(f"No pending approval #{approval_id}.")
    today = date.fromisoformat(row["run_date"])
    status = "approved" if approve else "rejected"
    conn.execute("UPDATE approvals SET status = ?, decided_by = ?, decided_on = ?, note = ? WHERE id = ?",
                 (status, by, row["run_date"], note, approval_id))  # the test world's date, not the computer's clock
    conn.commit()
    store.audit(conn, row["run_date"], row["idem_key"], row["target"], row["action_id"], status,
                {"by": by, "note": note})
    if not approve:
        if not quiet:
            print(f"#{approval_id} rejected by {by}.")
        return None
    eko = sqlite3.connect(DB_PATH)
    eko.row_factory = sqlite3.Row
    shops = {r["shop_id"]: dict(r) for r in eko.execute("SELECT * FROM shops")}
    harness = Harness(conn, shops, today, random.Random(approval_id))
    track = None
    started = conn.execute("SELECT detail FROM audit_log WHERE idem_key = ? AND status = 'queued_for_approval'",
                           (row["idem_key"],)).fetchone()
    if started:
        track = store.json.loads(started["detail"]).get("track")
    result = harness.request(row["target"], row["action_id"], row["cause"], row["confidence"], row["reason"],
                             approved_by=by, key=row["idem_key"], track=track)
    if not quiet:
        print(f"#{approval_id} approved by {by}: {result['status']} ({result['reason']})")
    return result


def main():
    ap = argparse.ArgumentParser(description="Approve or reject actions the worker asked for.")
    ap.add_argument("decision", nargs="?", choices=["approve", "reject"])
    ap.add_argument("approval_id", nargs="?", type=int)
    ap.add_argument("--by", default="reviewer")
    ap.add_argument("--note", default="")
    args = ap.parse_args()
    conn = store.connect()
    if not args.decision:
        list_pending(conn)
    else:
        decide(conn, args.approval_id, args.decision == "approve", args.by, args.note)


if __name__ == "__main__":
    main()
