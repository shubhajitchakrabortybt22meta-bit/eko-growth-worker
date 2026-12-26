"""The story of one shop (or district, or distributor): what the worker saw,
thought, did and found, day by day. Reads only the worker's own records.

    python -m src.story S177
    python -m src.story S050
    python -m src.story Gurdaspur        # group actions work too (district or distributor)
    python -m src.story S177 --truth     # also show the hidden reason and what really fixed it, for checking only

Run it after `python -m src.worker` (one day) or `python -m src.run_month` (30 days).
"""
import argparse
import json
import sqlite3
import textwrap

from .common import DB_PATH, HIDDEN_WORLD_PATH, load_json
from .store import WORKER_DB, verify_audit_chain

ORDER = {"CHECKED": 0, "THOUGHT": 1, "ASKED": 2, "DID": 3, "HEARD": 4}  # replies come in after the morning run
WIDTH = 92


def _rows(conn, sql, args):
    try:
        return conn.execute(sql, args).fetchall()
    except sqlite3.OperationalError:
        return []


def _pct(x):
    return "?" if x is None else f"{round(x * 100)}%"


def _wrap(text, indent):
    return textwrap.fill(text, width=WIDTH, initial_indent=indent, subsequent_indent=indent)


def collect(target):
    w = sqlite3.connect(WORKER_DB)
    w.row_factory = sqlite3.Row
    events = []

    # What it thought: show a diagnosis only when the top cause or confidence changes.
    last = None
    for d in _rows(w, "SELECT * FROM diagnoses WHERE shop_id = ? ORDER BY id", (target,)):
        key = (d["top_cause"], d["confidence"])
        if key == last:
            continue
        last = key
        lines = [f"{d['top_cause'].replace('_', ' ')}, {_pct(d['confidence'])} sure ({d['diagnoser']})"]
        try:
            body = json.loads(d["body"])
            top = (body.get("causes") or [{}])[0]
            lines += [f"evidence: {e}" for e in top.get("evidence", [])[:3]]
            lines += [f"assumption: {a}" for a in top.get("assumptions", [])[:1]]
        except (ValueError, TypeError, AttributeError):
            pass
        events.append((d["run_date"], "THOUGHT", lines))

    # What it heard from the shop.
    for r in _rows(w, "SELECT * FROM reply_readings WHERE shop_id = ? ORDER BY id", (target,)):
        flags = []
        if r["wants_help"]:
            flags.append("asks for help")
        if r["asks_money"]:
            flags.append("ASKS FOR MONEY")
        lines = [f"\"{r['text']}\"",
                 f"read by {r['reader']} as: {(r['cause'] or 'unknown').replace('_', ' ')}"
                 + (f"; {', '.join(flags)}" if flags else "")]
        events.append((r["date"], "HEARD", lines))

    # What it asked a person for.
    for a in _rows(w, "SELECT * FROM approvals WHERE target = ? ORDER BY id", (target,)):
        who = f" by {a['decided_by']} on {a['decided_on']}" if a["decided_by"] else ""
        events.append((a["run_date"], "ASKED", [f"{a['action_id']}: {a['status']}{who}",
                                                 f"why: {a['reason']}"]))

    # What it did, and what it found when it checked back.
    sent = {o["idem_key"]: o["body"] for o in _rows(w, "SELECT * FROM outbox WHERE shop_id = ?", (target,))}
    tasks = {t["idem_key"]: t["team"] for t in _rows(w, "SELECT * FROM tasks WHERE target = ?", (target,))}
    for i in _rows(w, "SELECT * FROM interventions WHERE target = ? ORDER BY id", (target,)):
        lines = [f"{i['action_id']} ({i['channel']}), check back on {i['follow_up_on']}"]
        if i["notes"]:
            lines.append(f"why: {i['notes']}")
        if i["idem_key"] in sent:
            lines.append(f"message sent: \"{sent[i['idem_key']]}\"")
        if i["idem_key"] in tasks:
            lines.append(f"task for the {tasks[i['idem_key']]} team")
        events.append((i["run_date"], "DID", lines))
        if i["outcome"] and i["outcome"] != "pending":
            events.append((i["outcome_on"] or i["follow_up_on"], "CHECKED",
                           [f"{i['action_id']} from {i['run_date']}: {i['outcome'].replace('_', ' ')}"]))

    audit_entries = len(_rows(w, "SELECT id FROM audit_log WHERE target = ?", (target,)))
    chain_ok, total, broken_at = verify_audit_chain(w)
    w.close()
    events.sort(key=lambda e: (e[0] or "", ORDER[e[1]]))
    return events, audit_entries, (chain_ok, total, broken_at)


def header(target):
    try:
        e = sqlite3.connect(DB_PATH)
        e.row_factory = sqlite3.Row
        s = e.execute("SELECT * FROM shops WHERE shop_id = ?", (target,)).fetchone()
        e.close()
    except sqlite3.Error:
        s = None
    if s is None:
        return f"{target}"
    return (f"{target}: {s['shop_type'].replace('_', ' ')}, {s['area_type']} {s['district']}, "
            f"distributor {s['distributor_id']}, joined {s['joined_on']}")


def main():
    ap = argparse.ArgumentParser(description="One shop's story, from the worker's own records.")
    ap.add_argument("target", help="a shop id like S177, a district like Gurdaspur, or a distributor like D07")
    ap.add_argument("--truth", action="store_true", help="also show the hidden reason and what really fixed it (for checking only)")
    args = ap.parse_args()
    target = args.target.strip()
    if target[:1].lower() in ("s", "d") and target[1:].isdigit():
        target = target.upper()

    if not WORKER_DB.exists():
        print("No worker records yet. Run `python -m src.worker` or `python -m src.run_month` first.")
        return

    events, audit_entries, (chain_ok, total, broken_at) = collect(target)
    print(header(target))
    print("What the worker saw, thought, did and found:\n")
    if not events:
        print("  Nothing yet: the worker hasn't acted on this one.")
    for day, kind, lines in events:
        print(f"{day}  {kind:<8} {lines[0]}")
        for extra in lines[1:]:
            print(_wrap(extra, " " * 21))
    print(f"\nAudit log: {audit_entries} entries for {target}. "
          f"Whole chain intact: {'yes' if chain_ok else f'NO, broken at entry {broken_at}'} ({total} entries).")

    if args.truth:
        try:
            hidden = {s["shop_id"]: s for s in load_json(HIDDEN_WORLD_PATH)["shops"]}
            if target in hidden:
                print(f"Hidden reason (the worker never reads this): "
                      f"{hidden[target].get('true_cause', '?').replace('_', ' ')}")
                if hidden[target].get("fixed_by"):
                    print(f"What really fixed it: {hidden[target]['fixed_by'].replace('_', ' ')}")
        except (OSError, KeyError, ValueError):
            print("Hidden reason: not available.")


if __name__ == "__main__":
    main()
