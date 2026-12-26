"""
Checks that the replay page's data (docs/run.js) is complete and agrees with itself.

Run:  python -m unittest discover tests -v
"""

import json
import re
import unittest

from src.common import CONFIG_DIR, ROOT, load_json

TEXT = (ROOT / "docs" / "run.js").read_text(encoding="utf-8")
RUN = json.loads(TEXT[TEXT.index("window.RUN = ") + len("window.RUN = "):].strip().rstrip(";"))


class ReplayDataTests(unittest.TestCase):
    def test_all_shops_and_days_are_there(self):
        self.assertEqual(len(RUN["shops"]), 200)
        self.assertEqual(sum(s["left_alone"] for s in RUN["shops"]), 100)
        for s in RUN["shops"]:
            self.assertEqual(len(s["open"]), RUN["days"] + 1, s["id"])

    def test_last_day_agrees_with_the_result(self):
        for g, name in enumerate(("worker", "comparison")):
            back = sum(s["back"][-1] for s in RUN["shops"] if s["stopped"] and s["left_alone"] == g)
            self.assertEqual(back, RUN["result"][name]["transacting_again"])

    def test_the_worker_never_touched_the_comparison_group(self):
        did = [s["id"] for s in RUN["shops"] if s["left_alone"] and any(e["kind"] in ("did", "asked") for e in s["events"])]
        self.assertEqual(did, [])

    def test_steps_that_need_a_yes_have_one(self):
        ask = {a for a, v in load_json(CONFIG_DIR / "playbook.json")["actions"].items() if v["permission"] == "ask"}
        for s in RUN["shops"]:
            for e in s["events"]:
                if e["kind"] == "did" and e["action"] in ask:
                    self.assertTrue(any(a["kind"] == "asked" and a["action"] == e["action"] and a["answer"] == "approved"
                                        for a in s["events"]), (s["id"], e["action"]))

    def test_eight_runs_are_there(self):
        self.assertEqual(len(RUN["eight"]), 8)

    def test_reasons_for_coming_back_add_up(self):
        for run in RUN["eight"]:
            self.assertEqual([sum(why) for why in run["why"]], run["back"], run["seed"])

    def test_the_stories_shown_first_really_worked(self):
        """The worker can be lucky and take the credit. The stories the page shows first must not be luck."""
        page = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        picks = {label: shop for shop, label in re.findall(r'\["(S\d+)", "([^"]+)"\]', page)}
        shops = {s["id"]: s for s in RUN["shops"]}

        def worked(shop):
            return [e["action"] for e in shops[shop]["events"] if e["kind"] == "checked" and e["result"] == "recovered"]

        for label in ("Distributor left", "Broken device", "Fee too high"):
            self.assertIn(shops[picks[label]]["fixed"][0], worked(picks[label]), label)
        lucky = picks["Came back by itself"]
        self.assertEqual(shops[lucky]["fixed"][0], "came back on its own")
        self.assertTrue(worked(lucky))


if __name__ == "__main__":
    unittest.main()
