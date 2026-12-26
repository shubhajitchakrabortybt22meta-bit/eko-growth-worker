"""
run_month.py - 30 days of the worker against a pretend world, with a comparison group.

Half the shops, picked at random, are left alone (the comparison group). The worker
looks after the other half. Each day:
  morning   the worker runs (detect, follow up, read replies, diagnose, act)
            a pretend reviewer approves or rejects what the worker asked for
  day       the pretend world reacts and one more day of business happens

At the end it compares the two groups.

Read the results carefully: the world's reactions are numbers we made up
(config/world.json). So this shows that the loop works (it acts, checks, learns,
hands over) and roughly how; it does NOT show how much real income it would add.

Run:  python -m src.run_month                 (rules, about 1-2 minutes)
      python -m src.run_month --diagnoser gemini
"""

import argparse
import random
import sqlite3
from collections import Counter
from datetime import date, timedelta

from src import simulator, store
from src.approvals import decide
from src.common import CONFIG_DIR, DB_PATH, REPORTS_DIR, ROOT, load_json, rupees, save_json
from src.detect import run_detection
from src.followup import learned_rates
from src.world import World
from src.worker import run_day

STOP_RULES = {"stopped_recently", "dormant", "kyc_deadline_near", "kyc_lapsed"}

# One run moves a lot by chance, so results are reported over 8 runs (seeds 11 to 18). The run
# shown by default, 11, is also the one closest to the average of those 8.
DEFAULT_SEED = 11
EIGHT_RUNS = ROOT / "docs" / "eight-runs.json"  # the page in docs/index.html shows these

# The pretend reviewer's simple policy, standing in for a person.
REVIEWER_BUDGET = {"incentive_offer": 3000, "field_visit": 5000}  # rupees for the month


def pretend_reviewer(conn, spent, playbook):
    """Approves what fits the budget, rejects the rest. A real person would read each reason."""
    for row in conn.execute("SELECT * FROM approvals WHERE status = 'pending' ORDER BY id").fetchall():
        action = row["action_id"]
        cost = playbook["actions"][action]["cost_rupees"]
        budget = REVIEWER_BUDGET.get(action)
        ok = budget is None or spent[action] + cost <= budget
        if ok:
            spent[action] += cost
        decide(conn, row["id"], ok, "pretend reviewer", "" if ok else "over this month's budget", quiet=True)


def snapshot(report):
    return {c["shop_id"]: c for c in report["cases"]}


def compare(start, end, control, conn, playbook, world):
    """Compare the worker's shops with the comparison group, on shops that needed attention at the start."""
    groups = {"worker": [], "comparison": []}
    for sid, c in start.items():
        if c["status"] == "needs_attention":
            groups["comparison" if sid in control else "worker"].append(sid)

    def portfolio(in_control):
        """Every shop in the group with enough history, not only the ones in trouble: the brief
        asks for month-on-month growth of the whole portfolio."""
        ids = [s for s, c in start.items() if (s in control) == in_control and c["status"] != "insufficient_data"]
        paise = lambda c: int(c["facts"]["earn_last30"].replace("Rs ", "").replace(",", "")) * 100
        before, after = sum(paise(start[s]) for s in ids), sum(paise(end[s]) for s in ids)
        return {"shops": len(ids), "before": before, "after": after,
                "shops_earning_more": sum(1 for s in ids if paise(end[s]) > paise(start[s]))}

    def why(sid):
        """What really brought this shop back. Only the pretend world knows; the worker can't see it."""
        by = world.by_id[sid].get("fixed_by")
        return {"distributor came back": "distributor", "came back on its own": "own", None: "own"}.get(by, "step")

    def stats(ids):
        stopped = [s for s in ids if {g["rule"] for g in start[s]["signals"]} & STOP_RULES]
        back = [s for s in stopped if end[s]["facts"]["days_since_txn"] <= 7]
        had_aeps = [s for s in ids if "aeps" in start[s]["facts"]["products"]]
        near = [s for s in had_aeps if 60 <= start[s]["facts"]["days_since_txn"] < 90]
        cliff = [s for s in had_aeps if start[s]["facts"]["days_since_txn"] < 90 <= end[s]["facts"]["days_since_txn"]]
        to_paise = lambda text: int(text.replace("Rs ", "").replace(",", "")) * 100
        before = sum(to_paise(start[s]["facts"]["earn_last30"]) for s in ids)
        after = sum(to_paise(end[s]["facts"]["earn_last30"]) for s in ids)
        return {"shops": len(ids), "stopped_at_start": len(stopped), "transacting_again": len(back),
                "why_back": {"step": 0, "distributor": 0, "own": 0, **Counter(why(s) for s in back)},
                "near_90_day_kyc_limit": len(near), "crossed_90_day_kyc_limit": len(cliff),
                "monthly_commission_before": before, "monthly_commission_after": after}

    w, c = stats(groups["worker"]), stats(groups["comparison"])
    actions = conn.execute("SELECT action_id, COUNT(*) n FROM interventions GROUP BY action_id").fetchall()
    cost = sum(playbook["actions"][r["action_id"]]["cost_rupees"] * r["n"] for r in actions)
    outcomes = Counter(r["outcome"] for r in conn.execute("SELECT outcome FROM interventions"))
    fixed_by = Counter(s.get("fixed_by") for s in world.shops if s.get("fixed_by"))

    # Honesty check: when the worker said an action worked, had the shop really recovered?
    honesty = Counter()
    for r in conn.execute("SELECT target, follow_up_on, outcome FROM interventions "
                          "WHERE outcome IN ('recovered', 'improved', 'no_change', 'no_response')"):
        shop = world.by_id.get(r["target"])
        if not shop:
            continue
        day = world.day_index(date.fromisoformat(r["follow_up_on"]))
        really = shop.get("recovered_day") is not None and shop["recovered_day"] <= day
        said = r["outcome"] in ("recovered", "improved")
        honesty[("said worked" if said else "said didn't work", "really recovered" if really else "not recovered")] += 1
    return {"worker": w, "comparison": c, "portfolio": {"worker": portfolio(False), "comparison": portfolio(True)},
            "actions": {r["action_id"]: r["n"] for r in actions},
            "action_cost_rupees": cost, "followup_outcomes": dict(outcomes),
            "hidden_world_fixes": dict(fixed_by),
            "follow_up_honesty": {f"{k[0]} / {k[1]}": v for k, v in sorted(honesty.items())},
            "learning": {f"{k[0]} / {k[1]}": {"tries": v[0], "worked": v[1]} for k, v in sorted(learned_rates(conn).items())}}


def run_month(days=30, seed=DEFAULT_SEED, diagnoser=None, model=None, ai_call=None, quiet=False, reader=None):
    simulator.main(quiet=True)                 # a fresh start: same six months of history
    rules = load_json(CONFIG_DIR / "rules.json")
    playbook = load_json(CONFIG_DIR / "playbook.json")
    eko = sqlite3.connect(DB_PATH)
    start_report = run_detection(eko, rules)
    start = snapshot(start_report)
    first_day = start_report["as_of"]

    rng = random.Random(seed)
    shop_ids = sorted(start)
    control = set(rng.sample(shop_ids, len(shop_ids) // 2))
    rival_shops = [sid for sid in shop_ids if sid not in control and start[sid]["status"] == "needs_attention"
                   and any(g["rule"] in ("declining_month", "long_decline", "sudden_drop") for g in start[sid]["signals"])]
    world = World(seed=seed, injector=rival_shops[0] if rival_shops else None)
    spent = Counter()

    for d in range(days):
        today = first_day + timedelta(days=d)
        run_day(as_of=today, diagnoser_kind=diagnoser, model=model, fresh=(d == 0), seed=seed + d,
                ai_call=ai_call, quiet=True, holdout=control, reader_kind=reader)
        conn = store.connect()
        pretend_reviewer(conn, spent, playbook)
        conn.close()
        world.step(today)
        if not quiet and (d + 1) % 5 == 0:
            print(f"  day {d + 1} of {days} done")

    world.save()
    end = snapshot(run_detection(eko, rules))
    conn = store.connect()
    result = compare(start, end, control, conn, playbook, world)
    result.update({"days": days, "first_day": first_day, "seed": seed, "comparison_group_size": len(control),
                   "comparison_shops": sorted(control),
                   "reviewer_spend_rupees": dict(spent), "audit_chain_ok": store.verify_audit_chain(conn)[0],
                   "injection_shop": world.injector})
    path = REPORTS_DIR / "month_summary.json"
    save_json(path, result)
    conn.close()        # close everything: Windows can't delete a database that is still open
    eko.close()
    world.close()
    if not quiet:
        print_month(result)
    return result


def why_text(y):
    return (f"{y['step']} because of a step, {y['distributor']} because their distributor returned, "
            f"{y['own']} on their own")


def print_month(r):
    w, c = r["worker"], r["comparison"]
    print(f"\n30-day test from {r['first_day']}: worker's shops vs comparison group (left alone)")
    print("Only shops that needed attention on day 1 are counted.\n")
    print(f"{'':<42}{'worker':>10}{'comparison':>12}")
    print(f"{'Shops needing attention':<42}{w['shops']:>10}{c['shops']:>12}")
    print(f"{'  of these, stopped on day 1':<42}{w['stopped_at_start']:>10}{c['stopped_at_start']:>12}")
    print(f"{'  transacting again by day 30':<42}{w['transacting_again']:>10}{c['transacting_again']:>12}")
    print(f"{'  60-89 days inactive on day 1':<42}{w['near_90_day_kyc_limit']:>10}{c['near_90_day_kyc_limit']:>12}")
    print(f"{'  hit the 90-day KYC limit this month':<42}{w['crossed_90_day_kyc_limit']:>10}{c['crossed_90_day_kyc_limit']:>12}")
    for label, key in (("Monthly commission, month before", "monthly_commission_before"),
                       ("Monthly commission, test month", "monthly_commission_after")):
        print(f"{label:<42}{rupees(w[key]):>10}{rupees(c[key]):>12}")
    wc = (w["monthly_commission_after"] - w["monthly_commission_before"]) / max(1, w["shops"])
    cc = (c["monthly_commission_after"] - c["monthly_commission_before"]) / max(1, c["shops"])
    print(f"{'Change per shop':<42}{rupees(wc):>10}{rupees(cc):>12}")
    pw, pc = r["portfolio"]["worker"], r["portfolio"]["comparison"]
    print(f"\nAll shops in each group, not only those in trouble ({pw['shops']} and {pc['shops']} with enough history):")
    print(f"{'Total commission, month before':<42}{rupees(pw['before']):>12}{rupees(pc['before']):>12}")
    print(f"{'Total commission, test month':<42}{rupees(pw['after']):>12}{rupees(pc['after']):>12}")
    print(f"{'Month-on-month change':<42}{pw['after'] / pw['before'] - 1:>+12.1%}{pc['after'] / pc['before'] - 1:>+12.1%}")
    print(f"\nActions taken: {r['actions']}")
    print(f"Cost of actions: {rupees(r['action_cost_rupees'] * 100)} (reviewer approved: {r['reviewer_spend_rupees']})")
    print(f"Follow-up results: {r['followup_outcomes']}")
    print("\nWhat the worker learned (tries -> worked):")
    for k, v in r["learning"].items():
        print(f"  {k:<45} {v['tries']:>3} -> {v['worked']}")
    h = r["follow_up_honesty"]
    said_ok = h.get("said worked / really recovered", 0) + h.get("said worked / not recovered", 0)
    said_no = h.get("said didn't work / really recovered", 0) + h.get("said didn't work / not recovered", 0)
    print("\nHonesty check (against the hidden truth):")
    if said_ok:
        print(f"  When it said an action worked, the shop had really recovered {h.get('said worked / really recovered', 0)} of {said_ok} times.")
    if said_no:
        right = h.get("said didn't work / not recovered", 0)
        print(f"  When it said an action didn't work, the shop really hadn't {right} of {said_no} times.")
    print(f"  Why the worker's {w['transacting_again']} stopped shops really came back: {why_text(w['why_back'])}.")
    print(f"\nAudit chain intact: {r['audit_chain_ok']}")
    print("\nThese results come from made-up shop reactions (config/world.json). They show the loop works,")
    print("not how much real income it would add.")


def print_range(results):
    """One line per run, then the range. Any change to the code or settings reshuffles the
    random draws, so a single run can move by a few shops. The range is the honest number."""
    def share(g):
        return g["transacting_again"] / max(1, g["stopped_at_start"])

    def change(g):
        return (g["monthly_commission_after"] - g["monthly_commission_before"]) / max(1, g["shops"])

    print(f"\n{len(results)} runs of {results[0][1]['days']} days, each with different random draws "
          "(a different comparison group and different shop reactions).\n")
    print(f"{'seed':<6}{'stopped shops back: worker':>28}{'comparison':>16}{'change/shop: worker':>21}"
          f"{'comparison':>12}{'cost':>11}")
    for seed, r in results:
        w, c = r["worker"], r["comparison"]
        wtxt = f"{w['transacting_again']} of {w['stopped_at_start']} ({share(w):.0%})"
        ctxt = f"{c['transacting_again']} of {c['stopped_at_start']} ({share(c):.0%})"
        print(f"{seed:<6}{wtxt:>28}{ctxt:>16}{rupees(change(w)):>21}{rupees(change(c)):>12}"
              f"{rupees(r['action_cost_rupees'] * 100):>11}")
    ws = [share(r["worker"]) for _, r in results]
    cs = [share(r["comparison"]) for _, r in results]
    better = sum(1 for a, b in zip(ws, cs) if a > b)

    def total(group, key):
        return sum(r[group][key] for _, r in results)

    parts = {g: (total(g, "transacting_again"), total(g, "stopped_at_start")) for g in ("worker", "comparison")}
    (wb, wn), (cb, cn) = parts["worker"], parts["comparison"]
    print(f"\nAll {len(results)} runs together: {wb} of {wn} stopped shops back with the worker ({wb / wn:.0%}), "
          f"{cb} of {cn} without it ({cb / cn:.0%}).")
    print(f"Single runs: worker {min(ws):.0%}-{max(ws):.0%}, comparison {min(cs):.0%}-{max(cs):.0%}. "
          f"The worker did better in {better} of {len(results)}.")
    why = {g: {k: sum(r[g]["why_back"][k] for _, r in results) for k in ("step", "distributor", "own")}
           for g in ("worker", "comparison")}
    print(f"Why they really came back (the worker can't see this). With the worker: {why_text(why['worker'])}. "
          f"Left alone: {why_text(why['comparison'])}.")
    growth = {g: sum(r["portfolio"][g]["after"] for _, r in results) / sum(r["portfolio"][g]["before"] for _, r in results) - 1
              for g in ("worker", "comparison")}
    print(f"Whole portfolio, month on month: {growth['worker']:+.1%} with the worker, {growth['comparison']:+.1%} without it.")
    cost = sum(r["action_cost_rupees"] for _, r in results) / len(results)
    print(f"Average cost of the actions: {rupees(cost * 100)} a month for the worker's 100 shops.")
    print("These come from made-up shop reactions (config/world.json): they show the loop works, "
          "not how much real income it would add.")


def main():
    ap = argparse.ArgumentParser(description="Run the worker for 30 days against a pretend world.")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--diagnoser", choices=["rules", "gemini"])
    ap.add_argument("--model")
    ap.add_argument("--reader", choices=["rules", "gemini"], help="who reads shop replies (default: config/models.json)")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED, help="random draws for the comparison group and the pretend world")
    ap.add_argument("--seeds", type=int, default=1, help="run several times with different draws and show the range")
    args = ap.parse_args()
    if args.seeds <= 1:
        run_month(args.days, seed=args.seed, diagnoser=args.diagnoser, model=args.model, reader=args.reader)
        return
    results = []
    for s in range(args.seed, args.seed + args.seeds):
        print(f"  run with seed {s}...")
        results.append((s, run_month(args.days, seed=s, diagnoser=args.diagnoser, model=args.model, quiet=True,
                                     reader=args.reader)))
    print_range(results)
    if len(results) == 8 and args.seed == DEFAULT_SEED:
        save_json(EIGHT_RUNS, [{"seed": s, "back": [r[g]["transacting_again"] for g in ("worker", "comparison")],
                                "stopped": [r[g]["stopped_at_start"] for g in ("worker", "comparison")],
                                "why": [[r[g]["why_back"][k] for k in ("step", "distributor", "own")] for g in ("worker", "comparison")],
                                "portfolio": [[r["portfolio"][g][k] for k in ("before", "after")] for g in ("worker", "comparison")],
                                "cost": r["action_cost_rupees"]} for s, r in results])
        print("\nSaved docs/eight-runs.json (the page shows these; run `python -m src.frontend` to refresh it).")
    print("\nThe data and worker records now hold the last run. Run without --seeds to see one run in full.")


if __name__ == "__main__":
    main()
