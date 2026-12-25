"""
check_detection.py - scores the detection step against the hidden truth.

The worker never sees data/hidden_world.json. This script does, so it can ask:
did the rules catch the shops that really have a problem, and did they leave the
healthy shops alone?

Run after the simulator and detection:  python -m evals.check_detection
"""

from collections import defaultdict

from src.common import CONFIG_DIR, HIDDEN_WORLD_PATH, REPORTS_DIR, load_json

STOP_RULES = {"stopped_recently", "dormant", "kyc_deadline_near", "kyc_lapsed"}
DECLINE_RULES = {"sudden_drop", "declining_month", "long_decline"}

# For each hidden story: which findings count as "caught it".
EXPECTED = {
    "competitor_incentive": DECLINE_RULES,
    "distributor_switched": STOP_RULES,
    "device_problem": {"high_failure"},
    "missing_product": {"missing_product"},
    "fee_burden": STOP_RULES,
    "personal_reason": STOP_RULES,
    "long_dormant": STOP_RULES,
    "new_shop": {"insufficient_data"},
}


def main():
    world = load_json(HIDDEN_WORLD_PATH)
    reports = sorted(REPORTS_DIR.glob("findings_*.json"), key=lambda p: p.stat().st_mtime)
    if not reports:
        raise SystemExit("No report found. Run: python -m src.detect")
    report = load_json(reports[-1])
    if report["data_until"] != world.get("history_end", report["data_until"]):
        raise SystemExit("This report uses data from after the first six months (the 30-day test adds days).\n"
                         "Start fresh: python -m src.simulator && python -m src.detect")
    cases = {c["shop_id"]: c for c in report["cases"]}
    outage = world["data_outage"]
    area = world["area_event"]

    rows = defaultdict(lambda: [0, 0])  # label -> [caught, total]
    misses = []
    for s in world["shops"]:
        case = cases[s["shop_id"]]
        fired = {sig["rule"] for sig in case["signals"]}
        stopped_before_outage = s["onset_day"] is not None and s["scenario"] in (
            "distributor_switched", "fee_burden", "personal_reason", "long_dormant") and s["onset_day"] < outage["days"][0]
        if s["district"] == outage["district"] and s["scenario"] != "new_shop" and not stopped_before_outage:
            label = "data outage (Gurdaspur): marked as data issue"
            ok = case["status"] == "data_issue"
        elif s["scenario"] in ("healthy_growing", "stable"):
            if s["district"] == area["district"]:
                label = "healthy, in area dip (Sangrur): not raised as own problem"
            else:
                label = "healthy elsewhere: left alone"
            ok = case["status"] != "needs_attention"
        else:
            label = s["scenario"]
            ok = bool(fired & EXPECTED[s["scenario"]])
        rows[label][0] += ok
        rows[label][1] += 1
        if not ok:
            misses.append((s["shop_id"], label, s["district"], sorted(fired) or ["(nothing)"]))

    print(f"Detection check against the hidden truth (report {reports[-1].name})\n")
    print(f"{'hidden story':<58}{'right':>7}{'of':>5}")
    for label in sorted(rows):
        ok, n = rows[label]
        print(f"{label:<58}{ok:>7}{n:>5}   {ok / n:.0%}")
    total_ok = sum(r[0] for r in rows.values())
    total = sum(r[1] for r in rows.values())
    print(f"{'ALL SHOPS':<58}{total_ok:>7}{total:>5}   {total_ok / total:.0%}")

    switching = world["switching_distributors"]
    found = report["group_findings"]["distributor_clusters"]
    print(f"\nSwitching distributors found: {sorted(found)} (hidden truth: {sorted(switching)})")
    print(f"Area dip found: {sorted(report['group_findings']['area_dips'])} (hidden truth: {area['district']})")
    print(f"Data outage found: {sorted(report['group_findings']['data_outages'])} (hidden truth: {outage['district']})")

    if misses:
        print("\nMissed or wrong:")
        for sid, label, district, fired in misses:
            print(f"  {sid} {district:<11} {label:<40} fired: {', '.join(fired)}")


if __name__ == "__main__":
    main()
