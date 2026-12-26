"""
planner.py - turns a diagnosis into one or two actions from the approved playbook.

Plain rules, no AI, checked in this order:
  1. The shop asked for money or credit -> hand it to a person. Only people handle that.
  2. A person is still deciding, or an earlier action is waiting for its result -> wait.
  3. Two recent steps didn't work -> hand it to a person instead of guessing again.
  4. AePS inactive 90+ days -> the KYC team (the worker never decides KYC).
     (Before that: a shop whose last step worked and whose last week is normal again is left
     alone. Its 30-day total still looks low because of the gap, but the problem is over.)
  5. Otherwise climb the cause's ladder: the cheapest step not tried in the last 30
     days. If unsure of the cause, ask the shop (a call) instead of guessing.
     Learning changes the order: an action that has worked well for this cause
     moves to the front, and one that keeps failing moves to the back.
  6. Add a KYC reminder near the 90-day limit, and a field visit request for big
     shops with a serious problem (a person approves visits).
  7. No WhatsApp consent: skip WhatsApp steps. A dead device (no withdrawals at all) skips
     them too: a self-help guide can't fix it (field visits, Dec 2026). So does a shop that
     has already complained more than once: it needs someone to answer, not a guide.

The harness checks every action again before anything happens.
"""

from datetime import date, timedelta

from src.followup import DECLINE_RULES, failed_steps

MIN_TRIES = 3        # learning only counts after this many tries
GOOD_ENOUGH = 0.3    # an action that works at least this often can move to the front
NOT_WORKING = 0.1    # an action that works less often than this (after 5 tries) moves to the back
BACK_TO_NORMAL = 0.85  # last week at least this share of a usual week counts as a normal week
ALREADY_COMPLAINED = 2  # a shop with this many device tickets in 30 days gets a call, not a how-to guide


def order_by_learning(ladder, cause, rates):
    """Reorder a ladder using what worked before. Returns (ladder, note)."""
    def rate(a):
        tries, wins = rates.get((cause, a), (0, 0))
        return wins / tries if tries else None

    known = [a for a in ladder if rates.get((cause, a), (0, 0))[0] >= MIN_TRIES]
    note = ""
    if known:
        best = max(known, key=rate)
        if rate(best) >= GOOD_ENOUGH and best != ladder[0]:
            ladder = [best] + [a for a in ladder if a != best]
            note = f"Learned: {best} worked {rate(best):.0%} of the time for {cause.replace('_', ' ')}, so it goes first."
    failing = [a for a in ladder if rates.get((cause, a), (0, 0))[0] >= 5 and rate(a) < NOT_WORKING]
    if failing:
        ladder = [a for a in ladder if a not in failing] + failing
        note += f" Learned: {', '.join(failing)} rarely works for {cause.replace('_', ' ')}, so it goes last."
    return ladder, note.strip()


def back_to_normal(case, recent, week_factor=1.0):
    """A step worked in the last 30 days, last week was a normal week, and nothing new is wrong."""
    if not any(a["outcome"] == "recovered" for a in recent):
        return False
    new_problem = {s["rule"] for s in case["signals"]} - DECLINE_RULES - {"missing_product"}
    f = case["facts"]
    normal_week = f["earn_last7_paise"] >= BACK_TO_NORMAL * week_factor * max(1, f["usual_week_paise"])
    return normal_week and not new_problem


def plan_actions(case, diagnosis, profile, memory, playbook, permissions, today, rates=None, week_factor=1.0):
    """Returns (actions, note). Each action is a dict: action_id, cause, confidence, why.
    `week_factor`: how a normal shop's last week compares with its usual one (see followup.py)."""
    rates = rates or {}
    signals = {s["rule"]: s for s in case["signals"]}
    top = diagnosis["causes"][0]
    cause, conf = top["cause"], top["confidence"]
    month_ago = today - timedelta(days=30)
    recent = [a for a in memory["past_actions"] if date.fromisoformat(a["run_date"]) >= month_ago]
    person_has_it = any(a["action_id"] == "human_review" for a in recent)

    # 1. Money or credit requests always go to a person.
    if diagnosis.get("needs_person"):
        if person_has_it:
            return [], "A person is already handling this shop."
        return [_act("human_review", cause, conf, diagnosis["needs_person"])], ""

    # 2. Wait for a person's decision, and for results of anything still pending.
    for w in memory.get("waiting_for_person", []):
        state = "a person to approve" if w["status"] == "pending" else "team capacity (already approved)"
        return [], f"Waiting for {state}: {w['action_id']}."
    for a in recent:
        if a["outcome"] == "pending" and a["follow_up_on"] and date.fromisoformat(a["follow_up_on"]) > today:
            return [], f"Waiting for the result of {a['action_id']} (check on {a['follow_up_on']})."

    # The last step worked and the shop is back to normal: don't bother it again.
    if back_to_normal(case, recent, week_factor):
        return [], "Back to normal since the last step worked. Left alone (its 30-day total still includes the gap)."

    # 3. Two steps didn't work: stop guessing, hand over.
    if person_has_it:
        return [], "A person is already handling this shop."
    if failed_steps(memory, month_ago) >= 2:
        return [_act("human_review", cause, conf, "Two steps in a row didn't work. A person should decide what's next.")], ""

    # 4. KYC lapsed.
    tried = {a["action_id"] for a in recent if a["outcome"] != "recovered"}
    if "kyc_lapsed" in signals:
        if "kyc_team_referral" in tried:
            return [], "Already with the KYC team."
        return [_act("kyc_team_referral", cause, conf, "AePS inactive 90+ days: KYC must be redone. The KYC team decides, not the worker.")], ""

    if cause == "area_wide_slowdown":
        return [], "Whole district is down; handled with one note to the regional team, no shop message."

    # 5. Choose the ladder, then let learning reorder it.
    if conf < permissions["min_confidence_to_act_on_cause"] or cause == "unknown":
        ladder_cause, why = "unknown", f"Not sure why ({cause}, {conf:.0%}), so ask the shop."
    else:
        ladder_cause, why = cause, f"{cause.replace('_', ' ')} ({conf:.0%} sure)."
    ladder, learned = order_by_learning(playbook["ladder"][ladder_cause], ladder_cause, rates)
    if learned:
        why += " " + learned
    if ladder_cause == "device_problem" and "product_stopped" in signals:
        ladder = [a for a in ladder if playbook["actions"][a]["channel"] != "whatsapp"]
        why += " The device looks dead (no attempts at all), so a WhatsApp guide won't fix it."
    tickets = case["facts"].get("tickets_30d", {}).get("DEVICE_ERROR", 0)
    if ladder_cause == "device_problem" and tickets >= ALREADY_COMPLAINED:
        ladder = [a for a in ladder if playbook["actions"][a]["channel"] != "whatsapp"]
        why += f" It has already raised {tickets} tickets, so no how-to guide."

    has_whatsapp = profile["whatsapp_status"] == permissions["whatsapp_needs_status"]
    chosen = next((a for a in ladder if a not in tried
                   and not (playbook["actions"][a]["channel"] == "whatsapp" and not has_whatsapp)), None)
    actions = [_act(chosen, cause, conf, why)] if chosen else []

    # 6. KYC deadline, and field visits for big shops.
    if "kyc_deadline_near" in signals and has_whatsapp and "wa_kyc_reminder" not in tried:
        actions.insert(0, _act("wa_kyc_reminder", cause, conf, signals["kyc_deadline_near"]["says"]))
    usual = int(case["usual_monthly_commission"].replace("Rs ", "").replace(",", ""))
    serious = any(s["severity"] in ("critical", "high") for s in case["signals"])
    if (usual >= permissions["big_shop_monthly_rupees"] and serious
            and "field_visit" not in tried and not any(a["action_id"] == "field_visit" for a in actions)
            and cause not in ("device_problem", "missing_product")):
        actions.append(_act("field_visit", cause, conf, f"Big shop (usually {case['usual_monthly_commission']} a month) with a serious problem."))

    if not actions:
        return [_act("human_review", cause, conf, "Every step for this cause was tried recently.")], ""
    return actions[:permissions["max_actions_per_shop_per_day"]], ""


def _act(action_id, cause, conf, why):
    return {"action_id": action_id, "cause": cause, "confidence": conf, "why": why}
