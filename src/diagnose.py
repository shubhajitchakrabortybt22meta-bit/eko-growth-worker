"""
diagnose.py - works out WHY a shop needs attention.

Two diagnosers give answers in the same shape, so we can compare them:
  rules   Fixed if-then logic. Free, instant, the same every time. Our baseline.
  gemini  An AI model reads the same context and explains the cause.

Every answer separates EVIDENCE (facts in the data) from ASSUMPTIONS (guesses),
and says "unknown" when the data can't tell. The AI's answer is checked before
it's used; if it's broken or invents a cause, we fall back to the rules answer.

The diagnosis never chooses actions. That's the planner's job, using only the
approved playbook.
"""

import json
import time

from src.common import CONFIG_DIR, ROOT, load_json
from src.llm import api_key, generate_json

STOP_RULES = {"stopped_recently", "dormant", "kyc_deadline_near", "kyc_lapsed"}
DECLINE_RULES = {"sudden_drop", "declining_month", "long_decline"}


class BadDiagnosis(Exception):
    """The AI's answer didn't follow the required shape or used a cause we don't allow."""


def _cause(cause, confidence, evidence, assumptions):
    return {"cause": cause, "confidence": round(confidence, 2), "evidence": evidence, "assumptions": assumptions}


# ---------- the rules diagnoser (baseline) ----------

def rules_diagnosis(ctx):
    rules = {s["rule"]: s for s in ctx["signals"]}
    facts, profile, tickets = ctx["facts"], ctx["profile"], ctx["tickets_last_60_days"]
    group = ctx["group_context"]
    causes, missing = [], []

    if "high_failure" in rules:
        ev = [rules["high_failure"]["says"]]
        if "DEVICE_ERROR" in tickets:
            ev.append(f"Raised {tickets['DEVICE_ERROR']['count']} device error tickets in 60 days.")
        causes.append(_cause("device_problem", 0.85 if len(ev) > 1 else 0.65, ev,
                             ["The failures come from this shop's device, not the bank's servers."]))

    if rules.keys() & STOP_RULES:
        stop_says = next(s["says"] for r, s in rules.items() if r in STOP_RULES)
        cluster = [c for c in group if c.startswith("distributor_cluster")]
        gap = facts.get("days_between_stop_and_plan_renewal")
        if cluster:
            causes.append(_cause("distributor_switched", 0.8,
                                 [stop_says, f"Several shops of the same distributor ({profile['distributor_id']}) stopped within days."],
                                 ["The distributor moved its shops to another platform."]))
        if profile["plan"] == "paid_monthly":
            ev = [stop_says, "Shop is on the paid monthly plan."]
            conf = 0.4
            if gap is not None and gap <= 3:
                ev.append(f"It stopped {gap} day(s) from its plan renewal day.")
                conf += 0.2
            if "PLAN_FEE_QUERY" in tickets:
                ev.append("Asked about the plan fee shortly before stopping.")
                conf += 0.2
            causes.append(_cause("fee_burden", conf, ev, ["The fee isn't worth it at this shop's volume."]))
        if not cluster and all(c["confidence"] < 0.6 for c in causes if c["cause"] != "device_problem"):
            causes.append(_cause("unknown", 0.5, [stop_says, "No tickets, no group pattern, no plan fee."],
                                 ["Could be personal reasons or a rival app; the data can't tell."]))
            causes.append(_cause("personal_reason", 0.3, [stop_says, "The shop also stopped opening the app."],
                                 ["The owner is away or ill."]))
            missing.append("Ask the owner why they stopped.")

    if rules.keys() & DECLINE_RULES and not any(c.startswith("area_dip") for c in group):
        decline_says = next(s["says"] for r, s in rules.items() if r in DECLINE_RULES)
        now, before = facts["logins_last14"] / 14, facts["logins_prev28"] / 28
        ev, conf = [decline_says], 0.45
        if "COMMISSION_QUERY" in tickets:
            ev.append(f"Asked about commission rates {tickets['COMMISSION_QUERY']['count']} time(s) in 60 days.")
            conf += 0.3
        if before and now >= 0.7 * before and "product_stopped" not in rules:
            # (When one service stopped dead, the owner opens the app for the others; that says nothing about a rival.)
            ev.append(f"Still opens the app ({now:.1f} times a day, was {before:.1f}).")
            conf += 0.15
        cause = "competitor_incentive" if conf >= 0.6 else "unknown"
        causes.append(_cause(cause, conf, ev, ["The business went to a rival app; we can't see other apps."]))
        missing.append("Ask whether they now use another app, and why.")

    if any(c.startswith("area_dip") for c in group):
        # One service stopping dead, or a pattern that has lasted three months, is not explained
        # by this month's area slowdown.
        own = rules.keys() & {"product_stopped", "cash_runs_out", "balance_runs_out_sunday"}
        causes.append(_cause("area_wide_slowdown", 0.45 if own else 0.7,
                             ["The whole district is down by a similar amount."],
                             ["A local event (harvest, strike, festival) is the cause."]))

    # From the field visits (docs/field-notes.md).
    if "product_stopped" in rules:
        says = rules["product_stopped"]["says"]
        causes.append(_cause("device_problem", 0.5, [says],
                             ["The fingerprint device is dead or its RD service expired, so the owner stopped trying "
                              "(a shop in the field visits had exactly this)."]))
        causes.append(_cause("competitor_incentive", 0.4, [says], ["Withdrawals moved to a rival app."]))
        missing.append("Ask whether the fingerprint device works.")
    if "transfer_failures" in rules:
        # Failures we can see in our own data come before a guess about a rival we can't see.
        causes.append(_cause("unknown", 0.65, [rules["transfer_failures"]["says"]],
                             ["Customers wait for refunds; shop owners said this is what makes them try another app. "
                              "No cause in the playbook fits, so a person should ask."]))
        missing.append("Ask whether customers are waiting for refunds.")
    if "cash_runs_out" in rules:
        causes.append(_cause("cash_shortage", 0.6, [rules["cash_runs_out"]["says"]],
                             ["The shop runs out of cash on rush days. It could also be shut on some of them."]))
    if "balance_runs_out_sunday" in rules:
        causes.append(_cause("float_shortage", 0.6, [rules["balance_runs_out_sunday"]["says"]],
                             ["The app balance runs out while banks are shut, and the owner can't top it up."]))

    if "missing_product" in rules:
        s = rules["missing_product"]
        causes.append(_cause("missing_product", 0.8 if not causes else 0.5, [s["says"]],
                             ["Customers here would use this product at this shop."]))

    # What the shop itself said is the strongest evidence we have.
    for said in ctx.get("shop_said", []):
        if said["read_as"] in (None, "unknown"):
            continue
        quote = f'Shop said on {said["date"]} ({said["channel"]}): "{said["text"]}"'
        same = next((c for c in causes if c["cause"] == said["read_as"]), None)
        if same:
            same["confidence"] = max(same["confidence"], 0.85)
            same["evidence"].append(quote)
            causes = [c for c in causes if c["cause"] != "unknown"]
        elif (said.get("reader") or "").startswith("gemini"):
            # The field test (build log E14): Gemini turned owners' words about problems outside the
            # playbook into a known cause. An AI reading that nothing in the data backs is a reason
            # to ask the owner, not to act.
            causes.append(_cause(said["read_as"], 0.5,
                                 [quote, f"{said['reader']} read this as {said['read_as'].replace('_', ' ')}, but nothing in the data points there."],
                                 ["The AI read the message right."]))
            missing.append("Ask the owner: the message and the data point different ways.")
        else:
            causes.append(_cause(said["read_as"], 0.85, [quote], ["The shop is telling the truth."]))
            causes = [c for c in causes if c["cause"] != "unknown"]
        break  # the newest message that says something

    if not causes:
        causes.append(_cause("unknown", 0.3, ["The rules fired, but no known pattern matches."], []))
        missing.append("Ask the owner.")

    causes.sort(key=lambda c: c["confidence"], reverse=True)
    top = causes[0]
    return {"causes": causes[:3], "missing_info": missing,
            "summary": f"Most likely {top['cause'].replace('_', ' ')} ({top['confidence']:.0%} sure)."}


# ---------- the AI diagnoser ----------

def check_ai_answer(text, allowed):
    """Turn the AI's reply into a diagnosis, or raise BadDiagnosis."""
    text = text.strip()
    if text.startswith("```"):  # some models wrap JSON in a code block
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise BadDiagnosis(f"Not valid JSON: {e}") from e
    causes = data.get("causes")
    if not isinstance(causes, list) or not 1 <= len(causes) <= 3:
        raise BadDiagnosis("'causes' must be a list of 1 to 3 items")
    clean = []
    for c in causes:
        if c.get("cause") not in allowed:
            raise BadDiagnosis(f"Cause '{c.get('cause')}' is not on the allowed list")
        conf = c.get("confidence")
        if not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
            raise BadDiagnosis(f"Confidence must be between 0 and 1, got {conf!r}")
        evidence, assumptions = c.get("evidence", []), c.get("assumptions", [])
        if not isinstance(evidence, list) or not isinstance(assumptions, list):
            raise BadDiagnosis("'evidence' and 'assumptions' must be lists")
        clean.append(_cause(c["cause"], float(conf), [str(x) for x in evidence][:5], [str(x) for x in assumptions][:5]))
    clean.sort(key=lambda c: c["confidence"], reverse=True)
    return {"causes": clean, "missing_info": [str(x) for x in data.get("missing_info", [])][:5],
            "summary": str(data.get("summary", ""))[:300]}


class Diagnoser:
    """Gives every case a diagnosis, using the brain chosen in config/models.json."""

    def __init__(self, kind=None, model=None, ai_call=None):
        cfg = load_json(CONFIG_DIR / "models.json")
        self.kind = kind or cfg["diagnoser"]
        self.gcfg = cfg["gemini"]
        self.model = model or self.gcfg["model"]
        playbook = load_json(CONFIG_DIR / "playbook.json")
        self.allowed = list(playbook["causes"])
        self.ai_call = ai_call or self._call_gemini  # tests can pass a fake model here
        self.stats = {"ai_calls": 0, "ai_failures": 0, "fallbacks": 0, "input_tokens": 0, "output_tokens": 0, "seconds": 0.0}
        if self.kind == "gemini":
            self.key = api_key(self.gcfg["api_key_env"]) if ai_call is None else None
            knowledge = (ROOT / "prompts" / "business_knowledge.md").read_text(encoding="utf-8")
            self.system = (ROOT / "prompts" / "diagnose_system.md").read_text(encoding="utf-8").format(
                allowed_causes=", ".join(self.allowed), business_knowledge=knowledge)

    @property
    def name(self):
        return "rules" if self.kind == "rules" else f"gemini:{self.model}"

    def _call_gemini(self, system, user):
        return generate_json(self.model, system, user, self.key, self.gcfg["timeout_seconds"])

    def diagnose(self, ctx):
        baseline = rules_diagnosis(ctx)
        if self.kind == "rules":
            return {**baseline, "diagnoser": "rules", "fallback": False}

        user = json.dumps(ctx, ensure_ascii=False, default=str)
        error = None
        for _attempt in range(self.gcfg["max_attempts"]):
            started = time.time()
            try:
                self.stats["ai_calls"] += 1
                text, tin, tout = self.ai_call(self.system, user if error is None else
                                               user + f"\n\nYour last answer was rejected: {error}. Reply with valid JSON in the required shape.")
                self.stats["input_tokens"] += tin
                self.stats["output_tokens"] += tout
                result = check_ai_answer(text, self.allowed)
                self.stats["seconds"] += time.time() - started
                return {**result, "diagnoser": self.name, "fallback": False}
            except Exception as e:  # any AI problem (network, quota, odd reply) must never stop the run
                self.stats["ai_failures"] += 1
                self.stats["seconds"] += time.time() - started
                error = str(e)[:200]
        # The AI failed twice: use the rules answer, and say so.
        self.stats["fallbacks"] += 1
        return {**baseline, "diagnoser": "rules (AI failed)", "fallback": True, "ai_error": error}
