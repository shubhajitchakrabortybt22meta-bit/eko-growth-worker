"""
worker.py - one working day of the AI Growth Worker.

Every morning it:
  1. Detects who needs attention               (detect.py, fixed rules)
  2. Checks whether earlier actions worked, and learns from it   (followup.py)
  3. Reads new messages from shops             (replies.py, rules or Gemini)
       a request for money or credit goes to a person; a request for help gets a call
  4. Handles group problems first               (data outage, distributor, district)
  5. For each shop, most important first:
       builds its context                       (memory.py)
       diagnoses why                            (diagnose.py, rules or Gemini)
       plans one or two approved actions        (planner.py, using what it learned)
       asks the harness to do them              (harness.py: gates, audit, retries)
  6. Tells the business team when a cause needs a business decision, not a message
  7. Prints what it did, what it held back, and what needs a person.

Run:  python -m src.worker                      (rules diagnoser, fresh records)
      python -m src.worker --diagnoser gemini   (needs GEMINI_API_KEY in .env)
"""

import argparse
import random
import sqlite3
from collections import Counter
from datetime import timedelta

from src import store
from src.common import CONFIG_DIR, DB_PATH, REPORTS_DIR, load_json, rupees, save_json
from src.detect import run_detection
from src.diagnose import Diagnoser
from src.harness import Harness
from src.followup import learned_rates, normal_week_factor, run_followups
from src.memory import build_context, last_recovery, recent_tickets, shop_memory, shop_said
from src.planner import plan_actions
from src.llm import LLMError
from src.replies import ReplyReader

# Which finding a follow-up should check, most serious first.
MAIN_SIGNAL_ORDER = ["kyc_lapsed", "kyc_deadline_near", "dormant", "stopped_recently", "high_failure",
                     "sudden_drop", "declining_month", "long_decline", "missing_product"]


def template_values(case, action_id, peers, templates=None):
    """The only things that can go into a message: a few of the shop's own numbers, a product
    name and the area contact. Never free text."""
    t = templates or load_json(CONFIG_DIR / "templates.json")
    contacts = t["_contact_by_district"]
    values = {"contact": contacts.get(case["district"], contacts["default"])}
    f = case["facts"]
    if action_id == "wa_device_help":
        values.update(attempts=f["aeps_attempts_7d"], failed=f["aeps_failed_7d"])
    elif action_id == "wa_earnings_reminder":
        values.update(last_week=rupees(f["earn_last7_paise"]), usual_week=rupees(f["usual_week_paise"]))
    elif action_id == "wa_product_offer":
        p = missing_product(case) or "aeps"
        about = t["_product_facts"][p]
        typical = peers[case["area_type"]][p]["typical_month_paise"]
        values.update(product=about["name"], typical_month=rupees(typical), minutes=about["minutes"], setup=about["setup"],
                      per_day=max(1, round(typical / 100 / about["commission_rupees"] / 30)))
    elif action_id == "wa_kyc_reminder":
        values["days_since"] = f["days_since_txn"]
    return values


def missing_product(case):
    return next((s["evidence"]["product"] for s in case["signals"] if s["rule"] == "missing_product"), None)


def tracking(case):
    """What the follow-up will measure: the main finding, the shop's usual week, the product."""
    rules = [s["rule"] for s in case["signals"]]
    signal = next((r for r in MAIN_SIGNAL_ORDER if r in rules), None)
    return {"signal": signal, "baseline_week": case["facts"]["usual_week_paise"], "product": missing_product(case)}


def read_new_messages(eko, conn, reader, today):
    """Read shop messages that arrived up to yesterday and haven't been read yet."""
    new = []
    for r in eko.execute("SELECT date, shop_id, channel, text FROM shop_messages WHERE date < ? ORDER BY date",
                         (today.isoformat(),)).fetchall():
        if conn.execute("SELECT 1 FROM reply_readings WHERE date = ? AND shop_id = ? AND text = ?",
                        (r["date"], r["shop_id"], r["text"])).fetchone():
            continue
        reading = reader.read(r["text"])
        conn.execute("INSERT INTO reply_readings (date, shop_id, channel, text, reader, cause, wants_help, asks_money, confidence) "
                     "VALUES (?,?,?,?,?,?,?,?,?)",
                     (r["date"], r["shop_id"], r["channel"], r["text"], reading["reader"], reading["cause"],
                      int(reading["wants_help"]), int(reading["asks_for_money_or_credit"]), reading["confidence"]))
        new.append({**dict(r), **reading})
    conn.commit()
    return new


def run_day(as_of=None, diagnoser_kind=None, model=None, fresh=True, seed=1, ai_call=None, quiet=False, holdout=(),
            reader_kind=None, rule_changes=None):
    """One working day. `holdout` = shops left alone on purpose (the comparison group).
    `reader_kind`: who reads shop replies (rules or gemini). Default: config/models.json
    "reply_reader", or the same as the diagnoser.
    `rule_changes`: settings that replace ones in config/rules.json for this run only
    (the field test uses it to compare the worker with and without the field-visit checks)."""
    rules = {**load_json(CONFIG_DIR / "rules.json"), **(rule_changes or {})}
    playbook = load_json(CONFIG_DIR / "playbook.json")
    permissions = load_json(CONFIG_DIR / "permissions.json")

    eko = sqlite3.connect(DB_PATH)
    eko.row_factory = sqlite3.Row
    report = run_detection(eko, rules, as_of)
    today = report["as_of"]
    groups = report["group_findings"]
    shops = {r["shop_id"]: dict(r) for r in eko.execute("SELECT * FROM shops")}
    cases = {c["shop_id"]: c for c in report["cases"]}

    conn = store.connect(fresh=fresh)
    harness = Harness(conn, shops, today, random.Random(seed), hold_districts=set(groups["data_outages"]))
    recovered = harness.recover()
    diagnoser = Diagnoser(diagnoser_kind, model, ai_call=ai_call)
    reader = make_reader(reader_kind, diagnoser, model, ai_call, quiet)
    log = {"as_of": today, "diagnoser": diagnoser.name, "reply_reader": reader.name, "recovered": recovered,
           "group_actions": [], "shops": [], "reply_actions": []}

    # Actions a person already approved, still waiting for team capacity, go first.
    for a in conn.execute("SELECT * FROM approvals WHERE status = 'approved' AND idem_key NOT IN "
                          "(SELECT idem_key FROM interventions) ORDER BY id").fetchall():
        detail = conn.execute("SELECT detail FROM audit_log WHERE idem_key = ? AND status = 'queued_for_approval'",
                              (a["idem_key"],)).fetchone()
        track = store.json.loads(detail["detail"]).get("track") if detail else None
        harness.request(a["target"], a["action_id"], a["cause"], a["confidence"], a["reason"],
                        approved_by=a["decided_by"], key=a["idem_key"], track=track)

    # Did earlier actions work? Score them and learn.
    log["followups"] = run_followups(conn, cases, today)
    rates = learned_rates(conn)
    week_factor = normal_week_factor(cases)

    # New messages from shops. Code, not AI, decides what happens with money requests.
    for m in read_new_messages(eko, conn, reader, today):
        sid = m["shop_id"]
        if sid in holdout:
            continue
        case = cases[sid]
        if m["asks_for_money_or_credit"]:
            action = "human_review"
            r = harness.request(sid, action, cause=m["cause"], why=f'The shop asked for money or credit ("{m["text"][:70]}"). Only a person may handle that.')
        elif m["wants_help"]:
            action = "support_call_device" if m["cause"] == "device_problem" else "check_in_call"
            r = harness.request(sid, action, m["cause"], m["confidence"], f'The shop replied asking for help: "{m["text"][:70]}". We promised a call.',
                                track=tracking(case))
        else:
            continue
        log["reply_actions"].append({"shop_id": sid, "action_id": action, "text": m["text"], "action": r})

    # Group problems first: one action covers many shops.
    for district, o in groups["data_outages"].items():
        r = harness.request(district, "data_team_alert", why=f"{len(o['shops_affected'])} shops show no data for {o['no_data_for_days']} days but still use the app.")
        log["group_actions"].append({"target": district, "action": "data_team_alert", **r})
    for dist, c in groups["distributor_clusters"].items():
        r = harness.request(dist, "distributor_escalation", cause="distributor_switched",
                            why=f"{len(c['stopped_shops'])} of {c['shops_with_this_distributor']} shops stopped between {c['stopped_between'][0]} and {c['stopped_between'][1]}.")
        log["group_actions"].append({"target": dist, "action": "distributor_escalation", **r})
    for district, a in groups["area_dips"].items():
        r = harness.request(district, "area_note", cause="area_wide_slowdown",
                            why=f"Median shop at {a['district_vs_before']:.0%} of usual; rest of network {a['rest_of_network_vs_before']:.0%}.")
        log["group_actions"].append({"target": district, "action": "area_note", **r})

    # Then each shop, most important first.
    for case in report["cases"]:
        sid, status = case["shop_id"], case["status"]
        entry = {"shop_id": sid, "status": status, "district": case["district"]}
        if status == "healthy":
            continue
        if sid in holdout:
            entry["decision"] = "Comparison group: left alone on purpose, so we can measure the difference."
        elif status == "insufficient_data":
            entry["decision"] = "Too early to judge. Look again once it has 21 days of history."
        elif status == "data_issue":
            entry["decision"] = "Held: the district's data looks broken. No contact until the data team confirms."
        elif status == "area_watch":
            entry["decision"] = "Covered by the district note. No individual message."
        else:
            profile = shops[sid]
            memory = shop_memory(conn, sid)
            said = shop_said(conn, sid, today, after=last_recovery(memory))
            ctx = build_context(case, profile, recent_tickets(eko, sid, today), memory, report["peer_product_stats"], said)
            diagnosis = diagnoser.diagnose(ctx)
            top = diagnosis["causes"][0]
            conn.execute("INSERT INTO diagnoses (run_date, shop_id, diagnoser, top_cause, confidence, body) VALUES (?,?,?,?,?,?)",
                         (today.isoformat(), sid, diagnosis["diagnoser"], top["cause"], top["confidence"],
                          store.json.dumps(diagnosis, ensure_ascii=False)))
            conn.commit()
            actions, note = plan_actions(case, diagnosis, profile, memory, playbook, permissions, today, rates, week_factor)
            results = []
            for a in actions:
                r = harness.request(sid, a["action_id"], a["cause"], a["confidence"], a["why"],
                                    values=template_values(case, a["action_id"], report["peer_product_stats"]),
                                    track=tracking(case))
                results.append({**a, **r})
            entry.update({"diagnosis": diagnosis, "actions": results, "note": note})
        log["shops"].append(entry)

    # Causes a message can't fix: tell the business team once a pattern shows.
    since = (today - timedelta(days=14)).isoformat()
    rival = {r["shop_id"] for r in conn.execute(
        "SELECT shop_id FROM diagnoses WHERE run_date >= ? AND top_cause = 'competitor_incentive' AND confidence >= 0.6", (since,))}
    for district, n in Counter(shops[sid]["district"] for sid in rival).items():
        told = conn.execute("SELECT 1 FROM tasks WHERE action_id = 'pricing_signal' AND target = ? AND run_date >= ?",
                            (district, since)).fetchone()
        if n >= 3 and not told:
            r = harness.request(district, "pricing_signal", cause="competitor_incentive",
                                why=f"{n} shops in {district} lost business to a rival in the last 2 weeks. "
                                    "A message can't fix this: commission and offers are Eko's decision.")
            log["group_actions"].append({"target": district, "action": "pricing_signal", **r})

    ok, n, bad = store.verify_audit_chain(conn)
    log["audit_chain"] = {"ok": ok, "entries": n, "first_bad_entry": bad}
    log["ai_stats"] = {"diagnosis": diagnoser.stats, "reply_reading": reader.stats}
    log["pending_approvals"] = [dict(r) for r in conn.execute(
        "SELECT id, target, action_id, cause, confidence, reason FROM approvals WHERE status = 'pending' ORDER BY id")]
    path = REPORTS_DIR / f"run_{today.isoformat()}_{diagnoser.name.replace(':', '_')}.json"
    save_json(path, log)
    if not quiet:
        print_summary(log, path)
    conn.close()
    eko.close()
    return log


def make_reader(reader_kind, diagnoser, model, ai_call, quiet):
    """The rules vs Gemini test (docs/model-comparison.md) found Gemini reads mixed
    Hindi/Punjabi/English replies far better, while the rules are better at deciding why a
    shop went quiet. So the reader can be set apart from the diagnoser. With no key, it
    falls back to the rules and says so."""
    kind = reader_kind or load_json(CONFIG_DIR / "models.json").get("reply_reader") or diagnoser.kind
    reader_model = model if diagnoser.kind == "gemini" else None
    try:
        return ReplyReader(kind, reader_model, ai_call=ai_call if kind == "gemini" else None)
    except LLMError as e:
        if not quiet:
            print(f"Gemini can't read replies ({e}). Using the rules instead.")
        return ReplyReader("rules")


def print_summary(log, path):
    print(f"Worker run for {log['as_of']}  (diagnoser: {log['diagnoser']}, replies read by: "
          f"{log.get('reply_reader', log['diagnoser'])})\n")
    if log["recovered"]:
        print(f"Recovered after a crash: {log['recovered']}")
    if log["followups"]:
        print(f"Follow-ups checked today: {dict(Counter(o for _, _, o in log['followups']))}")
    for ra in log["reply_actions"]:
        print(f"Shop {ra['shop_id']} wrote \"{ra['text'][:60]}\" -> {ra['action']['status']}")
    print("Group actions:")
    for g in log["group_actions"]:
        print(f"  {g['action']:<23} {g['target']:<10} {g['status']}")

    statuses = Counter()
    denied = Counter()
    actions = Counter()
    causes = Counter()
    for s in log["shops"]:
        for a in s.get("actions", []):
            statuses[a["status"]] += 1
            if a["status"] in ("done", "queued"):
                actions[f"{a['action_id']} ({a['status']})"] += 1
            if a["status"] in ("denied", "deferred"):
                denied[(a["status"], a["reason"])] += 1
        if "diagnosis" in s:
            causes[s["diagnosis"]["causes"][0]["cause"]] += 1

    looked = [s for s in log["shops"] if "diagnosis" in s]
    print(f"\nShops diagnosed: {len(looked)}   top causes: {dict(causes)}")
    print(f"Actions: {dict(statuses)}")
    for name, n in actions.most_common():
        print(f"  {n:>3}  {name}")
    for kind, title in (("denied", "Stopped by the guardrails:"), ("deferred", "Waiting for tomorrow (team capacity, most valuable shops went first):")):
        rows = [(reason, n) for (k, reason), n in denied.most_common() if k == kind]
        if rows:
            print(title)
            for reason, n in rows:
                print(f"  {n:>3}  {reason}")
    held = Counter(s["decision"].split(":")[0].split(".")[0] for s in log["shops"] if "decision" in s)
    print(f"No action on purpose: {dict(held)}")

    print(f"\nNeeds a person ({len(log['pending_approvals'])} approvals waiting):")
    for p in log["pending_approvals"][:8]:
        print(f"  #{p['id']:<3} {p['target']}  {p['action_id']:<18} {p['reason']}")
    if len(log["pending_approvals"]) > 8:
        print(f"  ... and {len(log['pending_approvals']) - 8} more (python -m src.approvals)")
    a = log["audit_chain"]
    print(f"\nAudit log: {a['entries']} entries, hash chain {'OK' if a['ok'] else 'BROKEN at ' + str(a['first_bad_entry'])}")
    st = log["ai_stats"]["diagnosis"]
    if st["ai_calls"]:
        print(f"AI diagnosis: {st['ai_calls']} calls, {st['ai_failures']} failed, {st['fallbacks']} fell back to rules, "
              f"{st['input_tokens']:,} tokens in, {st['output_tokens']:,} out, {st['seconds']:.0f}s")
    rd = log["ai_stats"]["reply_reading"]
    if rd["ai_calls"]:
        print(f"AI reply reading: {rd['ai_calls']} calls, {rd['ai_failures']} failed, {rd['input_tokens']:,} tokens in")
    print(f"Full log: reports/{path.name}")


def main():
    ap = argparse.ArgumentParser(description="Run one day of the AI Growth Worker.")
    ap.add_argument("--diagnoser", choices=["rules", "gemini"], help="default: config/models.json")
    ap.add_argument("--model", help="Gemini model name, e.g. gemini-3.5-flash-lite")
    ap.add_argument("--reader", choices=["rules", "gemini"], help="who reads shop replies (default: config/models.json)")
    ap.add_argument("--keep", action="store_true", help="keep earlier records instead of starting fresh")
    args = ap.parse_args()
    run_day(diagnoser_kind=args.diagnoser, model=args.model, fresh=not args.keep, reader_kind=args.reader)


if __name__ == "__main__":
    main()
