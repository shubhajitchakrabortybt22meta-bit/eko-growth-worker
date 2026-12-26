"""
Tests for the four checks added after the field visits (build log E13). No internet or API key needed.

Run:  python -m unittest discover tests -v
"""

import unittest
from datetime import date

from src.common import CONFIG_DIR, load_json
from src.detect import field_visit_signals
from src.diagnose import rules_diagnosis
from src.planner import plan_actions
from src.replies import rules_reading

RULES = load_json(CONFIG_DIR / "rules.json")
PLAYBOOK = load_json(CONFIG_DIR / "playbook.json")
PERMISSIONS = load_json(CONFIG_DIR / "permissions.json")
TODAY = date(2026, 12, 21)
SHOP = {"shop_id": "S1", "district": "Amritsar", "products": ["aeps", "dmt", "recharge"]}
USUAL = {"aeps_rush": 1.45, "dmt_sunday": 1.4, "dmt_fail_rate": 0.03}  # how a normal shop in the district behaves


def features(**changes):
    """A healthy, busy shop: withdrawals rise on rush days, transfers carry on on Sundays."""
    f = {"history_days": 180, "aeps_rush_ratio": 1.44, "aeps_active_share_12w": 0.95, "aeps_rest_day_txns": 8.0, "active_share_12w": 0.97, "active_days_14d": 14,
         "dmt_sunday_ratio": 1.38, "dmt_active_share_12w": 0.9, "dmt_weekday_txns": 5.0, "others_sunday_ratio": 0.55,
         "days_since_aeps": 1, "aeps_attempts_14d": 120, "aeps_regular_before": 0.95,
         "dmt_attempts_14d": 70, "dmt_success_14d": 68, "aeps_attempts_7d": 60, "aeps_success_7d": 56,
         "dmt_sundays": 12, "dmt_sunday_txns": 83, "aeps_rush_counts": [520, 1000, 30, 60]}
    f.update(changes)
    return f


def rules_fired(**changes):
    return {s["rule"] for s in field_visit_signals(SHOP, features(**changes), RULES, USUAL)}


def context(rule_names, said=()):
    changes = {k: v for r in rule_names for k, v in FIRES[r].items()}
    sigs = [s for s in field_visit_signals(SHOP, features(**changes), RULES, USUAL) if s["rule"] in rule_names]
    return {"signals": [{"rule": s["rule"], "says": s["says"], "evidence": s["evidence"]} for s in sigs],
            "facts": {"logins_last14": 28, "logins_prev28": 56}, "profile": {"plan": "free", "distributor_id": "D01"},
            "tickets_last_60_days": {}, "group_context": [], "shop_said": list(said)}


FIRES = {
    "cash_runs_out": {"aeps_rush_ratio": 1.0, "aeps_rush_counts": [480, 960, 30, 60]},
    "balance_runs_out_sunday": {"dmt_sunday_ratio": 0.3, "dmt_sunday_txns": 18},
    "product_stopped": {"days_since_aeps": 45, "aeps_attempts_14d": 0},
    "transfer_failures": {"dmt_success_14d": 56},
}


def plan(diag, rule_names, past=()):
    case = {"shop_id": "S1", "status": "needs_attention", "usual_monthly_commission": "Rs 3,000", "area_type": "urban",
            "signals": [{"rule": r, "severity": "medium", "says": r, "evidence": {}} for r in rule_names],
            "facts": {"days_since_txn": 1}}
    memory = {"past_diagnoses": [], "past_actions": list(past), "waiting_for_person": []}
    return plan_actions(case, diag, {"whatsapp_status": "consented"}, memory, PLAYBOOK, PERMISSIONS, TODAY)[0]


class FieldRuleTests(unittest.TestCase):
    def test_healthy_busy_shop_raises_nothing(self):
        self.assertEqual(rules_fired(), set())

    def test_each_check_fires_on_its_pattern(self):
        for rule, changes in FIRES.items():
            self.assertIn(rule, rules_fired(**changes), rule)

    def test_small_shops_are_too_noisy_to_judge(self):
        self.assertNotIn("cash_runs_out", rules_fired(aeps_rush_ratio=1.0, aeps_rest_day_txns=3.0, aeps_rush_counts=[90, 180, 30, 60]))
        self.assertNotIn("balance_runs_out_sunday", rules_fired(dmt_sunday_ratio=0.3, dmt_weekday_txns=1.0, dmt_sunday_txns=4))

    def test_shop_shut_on_sundays_is_not_a_balance_problem(self):
        self.assertNotIn("balance_runs_out_sunday", rules_fired(dmt_sunday_ratio=0.0, others_sunday_ratio=0.0))

    def test_no_district_pattern_means_no_cash_or_balance_finding(self):
        sigs = field_visit_signals(SHOP, features(aeps_rush_ratio=1.0, dmt_sunday_ratio=0.3), RULES, {})
        self.assertEqual({s["rule"] for s in sigs}, set())

    def test_dead_device_says_how_long_until_kyc(self):
        s = field_visit_signals(SHOP, features(**FIRES["product_stopped"]), RULES, USUAL)[0]
        self.assertIn("45 days left before AePS needs fresh KYC", s["says"])

    def test_failures_only_count_with_enough_attempts(self):
        self.assertNotIn("transfer_failures", rules_fired(dmt_attempts_14d=20, dmt_success_14d=15))


class FieldDiagnosisTests(unittest.TestCase):
    def test_cash_and_balance_get_their_own_causes(self):
        self.assertEqual(rules_diagnosis(context({"cash_runs_out"}))["causes"][0]["cause"], "cash_shortage")
        self.assertEqual(rules_diagnosis(context({"balance_runs_out_sunday"}))["causes"][0]["cause"], "float_shortage")

    def test_dead_device_is_a_guess_so_the_worker_asks(self):
        d = rules_diagnosis(context({"product_stopped"}))
        self.assertEqual(d["causes"][0]["cause"], "device_problem")
        self.assertLess(d["causes"][0]["confidence"], PERMISSIONS["min_confidence_to_act_on_cause"])
        self.assertEqual([a["action_id"] for a in plan(d, ["product_stopped"])], ["check_in_call"])

    def test_dead_device_skips_the_whatsapp_guide(self):
        said = [{"date": "2026-12-20", "channel": "whatsapp", "text": "Machine band hai, kisi ko bhejo.",
                 "read_as": rules_reading("Machine band hai, kisi ko bhejo.")["cause"]}]
        d = rules_diagnosis(context({"product_stopped"}, said))
        self.assertEqual(d["causes"][0]["cause"], "device_problem")
        self.assertEqual([a["action_id"] for a in plan(d, ["product_stopped"])], ["support_call_device"])

    def test_transfer_failures_ask_instead_of_guessing(self):
        d = rules_diagnosis(context({"transfer_failures"}))
        self.assertEqual(d["causes"][0]["cause"], "unknown")
        self.assertEqual([a["action_id"] for a in plan(d, ["transfer_failures"])], ["check_in_call"])

    def test_cash_shortage_calls_first_then_asks_the_area_team(self):
        d = rules_diagnosis(context({"cash_runs_out"}))
        self.assertEqual([a["action_id"] for a in plan(d, ["cash_runs_out"])], ["check_in_call"])
        called = {"run_date": "2026-12-10", "action_id": "check_in_call", "outcome": "no_change", "follow_up_on": "2026-12-20"}
        self.assertEqual([a["action_id"] for a in plan(d, ["cash_runs_out"], [called])], ["liquidity_help"])

    def test_ai_reading_the_data_doesnt_back_means_ask(self):
        # A refund complaint that Gemini read as a device problem (field test, build log E14).
        said = [{"date": "2026-12-20", "channel": "whatsapp", "text": "Failed transaction ka refund 5-7 din mein aata hai.",
                 "read_as": "device_problem", "reader": "gemini:gemini-3.5-flash-lite"}]
        d = rules_diagnosis(context({"transfer_failures"}, said))
        self.assertEqual(d["causes"][0]["cause"], "unknown")
        self.assertEqual([a["action_id"] for a in plan(d, ["transfer_failures"])], ["check_in_call"])

    def test_ai_reading_the_data_backs_still_counts(self):
        said = [{"date": "2026-12-20", "channel": "whatsapp", "text": "Machine band hai, kisi ko bhejo.",
                 "read_as": "device_problem", "reader": "gemini:gemini-3.5-flash-lite"}]
        d = rules_diagnosis(context({"product_stopped"}, said))
        self.assertEqual((d["causes"][0]["cause"], d["causes"][0]["confidence"]), ("device_problem", 0.85))

    def test_keyword_reading_works_as_before(self):
        said = [{"date": "2026-12-20", "channel": "whatsapp", "text": "machine kharab hai",
                 "read_as": "device_problem", "reader": "rules"}]
        d = rules_diagnosis(context({"transfer_failures"}, said))
        self.assertEqual((d["causes"][0]["cause"], d["causes"][0]["confidence"]), ("device_problem", 0.85))

    def test_owner_words_for_cash_and_balance(self):
        self.assertEqual(rules_reading("Customer hai, cash nahi hai.")["cause"], "cash_shortage")
        self.assertEqual(rules_reading("Sunday ko bank band, balance khatam.")["cause"], "float_shortage")


if __name__ == "__main__":
    unittest.main()
