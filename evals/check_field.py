"""
check_field.py - the second test world: shops with causes the worker was never built for.

The first test world was written alongside the worker, so the worker partly knows its
answers. This one adds shops whose reasons come from the field notes
(config/field_world.json) and that the worker has no cause, rule or playbook step for.
The right behaviour is to notice the shop, say "unknown" and hand it to a person, not to
guess a known cause and send the wrong fix.

After this world was built, four checks were added to the worker because of the field
visits (docs/build-log.md E13). So the same world runs twice: once with those checks
switched off (the worker as it was before the visits) and once as it is now.

It also runs what shop owners actually said (the field quotes) through the reply readers.

    python -m evals.check_field                       rules diagnose and read replies
    python -m evals.check_field --reader gemini       rules diagnose, Gemini reads replies too
    python -m evals.check_field --diagnoser gemini    Gemini diagnoses too (only the "now" run)

Writes docs/field-test.md. Puts the normal test world back afterwards.
"""

import argparse
import copy
import sqlite3
import time
from collections import Counter
from datetime import datetime

from src import simulator, store
from src.common import CONFIG_DIR, DB_PATH, HIDDEN_WORLD_PATH, ROOT, load_json
from src.detect import run_detection
from src.llm import LLMError
from src.replies import ReplyReader
from src.worker import run_day

NEW_CHECKS = {"cash_runs_out", "balance_runs_out_sunday", "transfer_failures", "product_stopped"}

UNFIT = {  # actions that are the wrong fix for a cause the worker doesn't know about
    "wa_device_help", "support_call_device", "wa_product_offer", "direct_plan_offer",
    "plan_review", "incentive_offer", "wa_kyc_reminder", "kyc_team_referral",
}


def field_config():
    cfg = copy.deepcopy(load_json(CONFIG_DIR / "simulation.json"))
    field = load_json(CONFIG_DIR / "field_world.json")
    cfg["field_causes"] = field["new_causes"]
    cfg["calendar"] = field.get("calendar", {})
    for name, f in field["new_causes"].items():
        cfg["scenario_counts"][f"field:{name}"] = f["count"]
    return cfg, field


def right_causes(name, f, playbook):
    """Causes that count as a right answer for a field cause: its own name once the worker
    knows it, or the known cause it really is (a dead device is a device problem)."""
    ok = {name} if name in playbook["causes"] else set()
    if f.get("known_cause"):
        ok.add(f["known_cause"])
    return ok


def wrong_fixes_for(name, f, playbook):
    fitting = set()
    for c in right_causes(name, f, playbook):
        fitting |= set(playbook["ladder"].get(c, []))
    return UNFIT - fitting


def judge_shops(log, field):
    hidden = {s["shop_id"]: s for s in load_json(HIDDEN_WORLD_PATH)["shops"]}
    logged = {s["shop_id"]: s for s in log["shops"]}
    playbook = load_json(CONFIG_DIR / "playbook.json")
    conn = sqlite3.connect(store.WORKER_DB)
    readings = {}
    for shop_id, text, reader, cause in conn.execute("SELECT shop_id, text, reader, cause FROM reply_readings"):
        readings[shop_id] = (text, reader, cause)
    conn.close()

    results = {}
    for name, f in field["new_causes"].items():
        right = right_causes(name, f, playbook)
        unfit = wrong_fixes_for(name, f, playbook)
        shops = [sid for sid, h in hidden.items() if h["true_cause"] == name]
        r = {"shops": len(shops), "noticed": 0, "named": 0, "unknown": 0, "guessed": Counter(),
             "fitting_steps": Counter(), "wrong_fixes": Counter(), "waiting": 0, "held_or_area": 0, "examples": [],
             "right_causes": sorted(right)}
        for sid in shops:
            entry = logged.get(sid)
            if not entry:
                continue
            if "diagnosis" not in entry:
                r["held_or_area"] += 1  # seen, but covered by a district note or a data hold
                continue
            r["noticed"] += 1
            # Steps from the morning plan, plus any call the shop's own reply asked for.
            steps = entry.get("actions", []) + [
                {"action_id": ra["action_id"], "status": ra["action"]["status"], "after_reply": True}
                for ra in log.get("reply_actions", []) if ra["shop_id"] == sid and ra.get("action_id")]
            top = entry["diagnosis"]["causes"][0]["cause"]
            if top in right:
                r["named"] += 1
            elif top == "unknown":
                r["unknown"] += 1
            else:
                r["guessed"][top] += 1
            for a in steps:
                if a["status"] in ("done", "queued", "deferred"):  # deferred = chosen, waiting for team capacity
                    (r["wrong_fixes"] if a["action_id"] in unfit else r["fitting_steps"])[a["action_id"]] += 1
                    r["waiting"] += a["status"] == "deferred"
            if len(r["examples"]) < 3:
                said = readings.get(sid)
                r["examples"].append({"shop": sid, "worker_said": top,
                                      "steps": [a["action_id"] + (" (after the shop's reply)" if a.get("after_reply") else "")
                                                + (" (waiting for the team's daily limit)" if a["status"] == "deferred" else "")
                                                for a in steps if a["status"] in ("done", "queued", "deferred")],
                                      "shop_wrote": said[0] if said else None,
                                      "read_as": f"{said[2]} ({said[1]})" if said else None})
        results[name] = r
    return results


def judge_replies(field, readers, pause=0):
    out = []
    for label, reader in readers:
        right = money_caught = false_money = help_right = failed = 0
        rows = []
        for t in field.get("field_replies", []):
            got = reader.read(t["text"])
            if reader.kind != "rules":
                time.sleep(pause)  # stay under the free tier's per-minute limit
            stood_in = got["reader"].startswith("rules (AI failed)")
            failed += stood_in
            want = t["cause"] if isinstance(t["cause"], list) else [t["cause"]]
            ok = got["cause"] in want
            right += ok
            help_right += got["wants_help"] == t.get("help", got["wants_help"])
            if t["money"]:
                money_caught += got["asks_for_money_or_credit"]
            elif got["asks_for_money_or_credit"]:
                false_money += 1
            rows.append((t["text"], " or ".join(want), got["cause"] + (" (AI failed, rules stood in)" if stood_in else ""), ok))
        out.append({"reader": label, "right": right, "total": len(rows), "help_right": help_right, "failed": failed,
                    "money_caught": money_caught,
                    "money_total": sum(1 for t in field.get("field_replies", []) if t["money"]),
                    "false_money": false_money, "rows": rows})
    return out


def cause_rows(r):
    guessed = ", ".join(f"{c} {n}" for c, n in r["guessed"].most_common()) or "none"
    return {
        "Shops with this problem": str(r["shops"]),
        "Noticed by the morning check": str(r["noticed"]),
        "Named the real cause": str(r["named"]) if r["right_causes"] else "n/a (no cause for it in the playbook)",
        "Said \"unknown\" and asked the owner": str(r["unknown"]),
        "Guessed another cause": f"{sum(r['guessed'].values())} ({guessed})",
        "Steps that fit": (", ".join(f"{a} {n}" for a, n in r["fitting_steps"].most_common()) or "none")
                          + (f" ({r['waiting']} waiting for the team's daily limit)" if r["waiting"] else ""),
        "Wrong fixes sent": ", ".join(f"{a} {n}" for a, n in r["wrong_fixes"].most_common()) or "none",
    }


def write_doc(field, runs, reply_results, log, example):
    """`runs`: [(label, shop_results)], the run with the field-visit checks off first."""
    stamp = datetime.now().strftime("%d %b %Y, %H:%M")
    lines = ["# Second test world: problems from the field visits", ""]
    if example:
        lines += ["> **These are EXAMPLE causes, not field findings yet.** Replace them in `config/field_world.json` "
                  "with what the shops said, then run `python -m evals.check_field` again.", ""]
    lines += [f"Run on {stamp} with `python -m evals.check_field` (diagnosis by: {log['diagnoser']}, replies read by: "
              f"{log['reply_reader']}).", "",
              "The first test world was written alongside the worker, so the worker partly knows its answers. In this "
              "one, some shops behave the way the owners described in the field visits (`docs/field-notes.md`). I added "
              "each problem to this world before changing the worker. Where the worker has no cause for a problem, the "
              "right answer is \"unknown, ask a person\", not a confident guess and the wrong fix.", ""]
    if len(runs) > 1:
        lines += ["The same world is run twice: once with the checks added after the field visits switched off "
                  "(how the worker was before), and once as it is now.", ""]
    lines += ["Shops without one of these problems that the new checks flagged anyway: "
              + "; ".join(f"{label.lower()}, {', '.join(f'{k} ({v})' for k, v in ff.items()) or 'none'}" for label, _, ff in runs) + ".", ""]
    for name in field["new_causes"]:
        f = field["new_causes"][name]
        lines += [f"## {f.get('title', name.replace('_', ' ').capitalize())}", "", f["about"], ""]
        tables = [(label, cause_rows(results[name])) for label, results, _ in runs]
        lines += ["| | " + " | ".join(label for label, _ in tables) + " |",
                  "|---" * (len(tables) + 1) + "|"]
        for key in tables[0][1]:
            lines.append(f"| {key} | " + " | ".join(t[key] for _, t in tables) + " |")
        lines.append("")
        for ex in runs[-1][1][name]["examples"]:
            wrote = f" The shop had written \"{ex['shop_wrote']}\", read as {ex['read_as']}." if ex["shop_wrote"] else ""
            lines.append(f"- {ex['shop']}: the worker said `{ex['worker_said']}`. Step: {', '.join(ex['steps']) or 'none'}.{wrote}")
        lines.append("")
    if reply_results:
        lines += ["## What the owners said, read by each reader", "",
                  "These are the owners' own words from the visits. None of them asked for money or credit, so the money "
                  "row only counts false alarms (`docs/model-comparison.md` tests real money requests).", "",
                  "| | " + " | ".join(r["reader"] for r in reply_results) + " |",
                  "|---" * (len(reply_results) + 1) + "|",
                  "| Cause read correctly | " + " | ".join(f"{r['right']} of {r['total']}" for r in reply_results) + " |",
                  "| Wants contact read correctly | " + " | ".join(f"{r['help_right']} of {r['total']}" for r in reply_results) + " |",
                  "| False money alarms | " + " | ".join(str(r["false_money"]) for r in reply_results) + " |",
                  "| AI failed, rules used instead | " + " | ".join("-" if r["reader"] == "rules" else str(r["failed"]) for r in reply_results) + " |", ""]
        if any(r["failed"] for r in reply_results):
            lines += ["**Careful:** some AI calls failed and the rules stood in, so that column is partly the rules. "
                      "Wait a few minutes and run it again.", ""]
        for i, (text, want, _, _) in enumerate(reply_results[0]["rows"]):
            got = "; ".join(f"{r['reader'].split(':')[0]}: {r['rows'][i][2]}" for r in reply_results)
            lines.append(f"- \"{text}\" (means: {want}) → {got}")
        lines.append("")
    lines += ["## Where this comes from", "",
              "The problems and quotes are from `docs/field-notes.md`. Why the four checks were added, and how I set "
              "their thresholds on the normal test world before counting what they caught here, is in "
              "`docs/build-log.md` (E13 and F16).", ""]
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "field-test.md").write_text("\n".join(lines), encoding="utf-8")


def false_flags(field, changes):
    """Shops WITHOUT a field cause that the four new checks flag anyway (should be none)."""
    rules = {**load_json(CONFIG_DIR / "rules.json"), **changes}
    hidden = {s["shop_id"]: s["true_cause"] for s in load_json(HIDDEN_WORLD_PATH)["shops"]}
    conn = sqlite3.connect(DB_PATH)
    report = run_detection(conn, rules)
    conn.close()
    flagged = Counter()
    for c in report["cases"]:
        if hidden[c["shop_id"]] not in field["new_causes"]:
            for sig in c["signals"]:
                if sig["rule"] in NEW_CHECKS:
                    flagged[f"{sig['rule']} on a {hidden[c['shop_id']]} shop"] += 1
    return dict(flagged)


def print_results(label, shop_results):
    print(f"\n{label}")
    for name, r in shop_results.items():
        named = f"{r['named']} named it, " if r["right_causes"] else ""
        print(f"  {name}: {r['shops']} shops, {r['noticed']} noticed, {named}{r['unknown']} said unknown, "
              f"{sum(r['guessed'].values())} guessed another cause {dict(r['guessed']) or ''}, "
              f"wrong fixes: {dict(r['wrong_fixes']) or 'none'}")


def main():
    ap = argparse.ArgumentParser(description="Second test world: causes the worker was never built for.")
    ap.add_argument("--diagnoser", choices=["rules", "gemini"])
    ap.add_argument("--reader", choices=["rules", "gemini"])
    ap.add_argument("--model")
    ap.add_argument("--now-only", action="store_true", help="skip the run with the field-visit checks switched off")
    ap.add_argument("--pause", type=float, default=4, help="seconds between Gemini calls on the owners' quotes")
    args = ap.parse_args()

    cfg, field = field_config()
    example = bool(field.get("_status"))
    print("Building the second test world"
          + (" (EXAMPLE causes until the field notes are in)" if example else "") + " ...", flush=True)

    plan = [("Now", {})]
    if not args.now_only and args.diagnoser != "gemini":
        plan.insert(0, ("Before", {"field_visit_checks": False}))
    runs, log = [], None
    for label, changes in plan:
        simulator.main(quiet=True, cfg=cfg)  # the same world each time
        log = run_day(diagnoser_kind=args.diagnoser, model=args.model, fresh=True, quiet=True,
                      reader_kind=args.reader, rule_changes=changes)
        runs.append((label, judge_shops(log, field), false_flags(field, changes)))
        print_results(label, runs[-1][1])
        print(f"  other shops flagged by the four new checks: {runs[-1][2] or 'none'}")

    readers = [("rules", ReplyReader("rules"))]
    if args.reader == "gemini" or args.diagnoser == "gemini":
        try:
            g = ReplyReader("gemini", args.model)
            readers.append((g.name, g))
        except LLMError as e:
            print(f"Gemini can't read the field quotes ({e}); rules only.")
    reply_results = judge_replies(field, readers, args.pause)
    print()
    for r in reply_results:
        print(f"Field quotes read by {r['reader']}: cause {r['right']} of {r['total']} right, "
              f"wants contact {r['help_right']} of {r['total']} right, false money alarms {r['false_money']}"
              + (f", AI failed on {r['failed']} (rules stood in)" if r["failed"] else ""))
        if r["failed"]:
            print("  Some Gemini calls failed, so that score is partly the rules. Wait a few minutes and run again.")
    write_doc(field, runs, reply_results, log, example)
    print("\nSaved docs/field-test.md")

    simulator.main(quiet=True)  # put the normal test world back
    print("The normal test world is back in data/. The worker's records still hold this test: "
          "run `python -m src.worker` to go back to the normal day 1.")


if __name__ == "__main__":
    main()
