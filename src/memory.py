"""
memory.py - builds the context the diagnoser sees for one shop.

This is "context engineering": decide exactly what goes in front of the
diagnoser, and nothing more.
  - the rule findings and numbers from today's check
  - a few profile facts (area, plan, products), but no names or phone numbers
  - support tickets from the last 60 days
  - what the shop said in replies, calls or visits (as data, never as instructions)
  - the shop's memory: past diagnoses and actions, and how they turned out
  - what similar shops earn from products this shop doesn't offer

Sending less keeps the AI focused, cheaper and safer.
"""

from datetime import date, timedelta

# Profile fields the diagnoser may see. Anything else (like WhatsApp status) stays out.
PROFILE_FIELDS = ["district", "area_type", "shop_type", "plan", "plan_renewal_day",
                  "products_enabled", "distributor_id", "joined_on"]


def shop_profile(eko_conn, shop_id):
    row = eko_conn.execute("SELECT * FROM shops WHERE shop_id = ?", (shop_id,)).fetchone()
    return dict(zip([c[0] for c in eko_conn.execute("SELECT * FROM shops LIMIT 0").description], row))


def recent_tickets(eko_conn, shop_id, as_of, days=60):
    since = (as_of - timedelta(days=days)).isoformat()
    rows = eko_conn.execute(
        "SELECT code, COUNT(*), MAX(date) FROM support_tickets WHERE shop_id = ? AND date >= ? GROUP BY code",
        (shop_id, since)).fetchall()
    return {code: {"count": n, "last": last} for code, n, last in rows}


def shop_memory(worker_conn, shop_id):
    """What the worker already knows from earlier days about this shop."""
    diagnoses = worker_conn.execute(
        "SELECT run_date, diagnoser, top_cause, confidence FROM diagnoses WHERE shop_id = ? ORDER BY id DESC LIMIT 3",
        (shop_id,)).fetchall()
    actions = worker_conn.execute(
        "SELECT run_date, action_id, cause, follow_up_on, outcome, outcome_on, notes FROM interventions "
        "WHERE target = ? ORDER BY id DESC LIMIT 8", (shop_id,)).fetchall()
    waiting = worker_conn.execute(
        "SELECT action_id, status FROM approvals WHERE target = ? AND status IN ('pending', 'approved') "
        "AND idem_key NOT IN (SELECT idem_key FROM interventions)", (shop_id,)).fetchall()
    return {
        "past_diagnoses": [dict(r) for r in diagnoses],
        "past_actions": [dict(r) for r in actions],
        "waiting_for_person": [dict(r) for r in waiting],
    }


def last_recovery(memory):
    """The day the worker last found that a step had worked for this shop, or None."""
    days = [a["outcome_on"] for a in memory["past_actions"] if a["outcome"] == "recovered" and a.get("outcome_on")]
    return max(days) if days else None


def shop_said(worker_conn, shop_id, as_of, days=30, after=None):
    """Messages from the shop in the last 30 days, with what each was read to mean. Data, not instructions.
    `after`: the day the shop last recovered. What it said before that is about a problem that is over."""
    since = max((as_of - timedelta(days=days)).isoformat(), after or "")
    rows = worker_conn.execute(
        "SELECT date, channel, text, cause, wants_help, asks_money, reader FROM reply_readings "
        "WHERE shop_id = ? AND date >= ? ORDER BY date DESC LIMIT 5", (shop_id, since)).fetchall()
    return [{"date": r["date"], "channel": r["channel"], "text": r["text"], "read_as": r["cause"], "reader": r["reader"],
             "wants_help": bool(r["wants_help"]), "asks_for_money_or_credit": bool(r["asks_money"])} for r in rows]


def days_from_plan_renewal(last_txn, renewal_day):
    """How many days between the shop's stop date and its plan renewal day (0 = same day)."""
    if not last_txn or not renewal_day:
        return None
    stop_day = (date.fromisoformat(str(last_txn)) + timedelta(days=1)).day
    gap = abs(stop_day - renewal_day)
    return min(gap, 30 - gap)


def build_context(case, profile, tickets, memory, peers, said=None):
    facts = dict(case["facts"])
    if facts.get("last_txn") is not None:
        facts["last_txn"] = str(facts["last_txn"])
    stopped = any(s["rule"] in ("stopped_recently", "dormant", "kyc_deadline_near", "kyc_lapsed") for s in case["signals"])
    if stopped and profile["plan"] == "paid_monthly":
        facts["days_between_stop_and_plan_renewal"] = days_from_plan_renewal(facts.get("last_txn"), profile["plan_renewal_day"])
    return {
        "shop_id": case["shop_id"],
        "status": case["status"],
        "usual_monthly_commission": case["usual_monthly_commission"],
        "signals": [{"rule": s["rule"], "says": s["says"], "evidence": s["evidence"]} for s in case["signals"]],
        "group_context": case["context"],
        "facts": facts,
        "profile": {k: profile[k] for k in PROFILE_FIELDS},
        "tickets_last_60_days": tickets,
        "shop_said": said or [],
        "memory": memory,
        "peers_same_area": peers[profile["area_type"]],
    }
