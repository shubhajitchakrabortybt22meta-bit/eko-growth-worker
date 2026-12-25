"""
followup.py - checks whether earlier actions worked, and learns from the answer.

For each action whose check-back date has come, it looks at the shop's data today,
compared with how a normal shop did the same week (so a busy week doesn't count as success):
  recovered    the problem is gone: transacting again, failures down, earnings back,
               or the new product started
  improved     better, but not fully back
  no_change    the shop replied, but nothing changed
  no_response  no reply and no change

Each result goes into the learning table: for every cause and action, how many
times it was tried and how many times it worked. The planner reads this table.
"""

from datetime import date

STOP_RULES = {"stopped_recently", "dormant", "kyc_deadline_near", "kyc_lapsed"}
DECLINE_RULES = {"sudden_drop", "declining_month", "long_decline"}
NOT_LEARNED = {"human_review"}  # hand-overs to people aren't scored


def normal_week_factor(cases_by_shop):
    """How a normal (healthy) shop's last week compares with its usual week. Early in the month,
    pension withdrawals lift every shop; without this, the worker would take credit for the calendar."""
    ratios = sorted(c["facts"]["earn_last7_paise"] / c["facts"]["usual_week_paise"]
                    for c in cases_by_shop.values()
                    if c["status"] == "healthy" and c["facts"]["usual_week_paise"] > 0)
    return ratios[len(ratios) // 2] if ratios else 1.0


def judge(intervention, case, replied, week_factor=1.0):
    """Did this action work? Uses only Eko's data, never the hidden truth."""
    signal, f = intervention["signal"], case["facts"] if case else None
    outcome = None
    if f is not None:
        if signal in STOP_RULES:
            outcome = "recovered" if f["days_since_txn"] <= 3 else None
        elif signal == "high_failure":
            fail, attempts = f["aeps_failure_7d"], f["aeps_attempts_7d"]
            if attempts >= 5 and fail is not None:
                outcome = "recovered" if fail < 0.15 else "improved" if fail < 0.25 else None
        elif signal in DECLINE_RULES:
            ratio = f["earn_last7_paise"] / max(1, intervention["baseline_week"] or 1) / week_factor
            outcome = "recovered" if ratio >= 0.85 else "improved" if ratio >= 0.65 else None
        elif signal == "missing_product":
            outcome = "recovered" if intervention["product"] in f["products"] else None
    return outcome or ("no_change" if replied else "no_response")


def run_followups(conn, cases_by_shop, today):
    """Score every action that is due today. Returns a list of (shop, action, outcome)."""
    due = conn.execute(
        "SELECT * FROM interventions WHERE outcome = 'pending' AND follow_up_on <= ? ORDER BY id",
        (today.isoformat(),)).fetchall()
    results = []
    week_factor = normal_week_factor(cases_by_shop)
    for row in due:
        target, action = row["target"], row["action_id"]
        if action in NOT_LEARNED or row["signal"] is None:
            outcome = "handed_over" if action in NOT_LEARNED else "closed"  # alerts and hand-overs aren't scored
        else:
            replied = conn.execute("SELECT 1 FROM reply_readings WHERE shop_id = ? AND date >= ?",
                                   (target, row["run_date"])).fetchone() is not None
            outcome = judge(dict(row), cases_by_shop.get(target), replied, week_factor)
            learn(conn, row["cause"], action, worked=outcome in ("recovered", "improved"))
        conn.execute("UPDATE interventions SET outcome = ?, outcome_on = ? WHERE id = ?",
                     (outcome, today.isoformat(), row["id"]))
        results.append((target, action, outcome))
    conn.commit()
    return results


def learn(conn, cause, action_id, worked):
    conn.execute("INSERT OR IGNORE INTO learning (cause, action_id) VALUES (?, ?)", (cause, action_id))
    conn.execute("UPDATE learning SET tries = tries + 1, successes = successes + ? WHERE cause = ? AND action_id = ?",
                 (1 if worked else 0, cause, action_id))


def learned_rates(conn):
    """{(cause, action): (tries, successes)} from everything followed up so far."""
    return {(r["cause"], r["action_id"]): (r["tries"], r["successes"]) for r in conn.execute("SELECT * FROM learning")}


def failed_steps(memory, since):
    """How many recent actions for this shop didn't work."""
    return sum(1 for a in memory["past_actions"]
               if a["outcome"] in ("no_change", "no_response") and date.fromisoformat(a["run_date"]) >= since)
