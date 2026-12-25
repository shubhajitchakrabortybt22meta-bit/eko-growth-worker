"""
world.py - the pretend real world for the 30-day test. The worker never reads this code's data.

Each day it:
  1. Looks at what the worker did that morning (messages, calls, visits), like real
     shops receiving them.
  2. Decides, with hidden made-up chances (config/world.json), whether each shop
     replies, fixes its problem, or ignores the worker.
  3. Lets some shops come back on their own (e.g. the owner returns from a wedding).
  4. Runs one more day of business and adds it to Eko's data.

Because we wrote these reactions ourselves, the 30-day results show that the loop
works. They don't show how much real income it would add.
"""

import random
import sqlite3
from datetime import date, timedelta

from src.common import CONFIG_DIR, DB_PATH, HIDDEN_WORLD_PATH, load_json, save_json
from src.simulator import simulate_day
from src.store import WORKER_DB


class World:
    def __init__(self, seed=5, injector=None):
        self.cfg = load_json(CONFIG_DIR / "simulation.json")
        self.react = load_json(CONFIG_DIR / "world.json")
        self.hidden = load_json(HIDDEN_WORLD_PATH)
        self.shops = self.hidden["shops"]
        self.by_id = {s["shop_id"]: s for s in self.shops}
        self.rng = random.Random(seed)
        self.start = date.fromisoformat(self.cfg["start_date"])
        self.cfg["area_event"]["to_day"] = self.react["area_event_ends_day"]
        self.eko = sqlite3.connect(DB_PATH)
        self.eko.execute("CREATE TABLE IF NOT EXISTS shop_messages (date TEXT, shop_id TEXT, channel TEXT, text TEXT)")
        self.seen = set()       # worker actions already reacted to
        self.injector = injector  # one shop that will try to give the worker orders

    def day_index(self, d):
        return (d - self.start).days

    def close(self):
        self.eko.close()

    # ---------- 1 and 2: react to the worker ----------

    def _actions_on(self, today):
        worker = sqlite3.connect(WORKER_DB)
        rows = worker.execute(
            "SELECT idem_key, target, action_id, channel FROM interventions WHERE run_date = ?", (today.isoformat(),)).fetchall()
        worker.close()
        return [r for r in rows if r[0] not in self.seen]

    def react_to_worker(self, today):
        day = self.day_index(today)
        for key, target, action_id, channel in self._actions_on(today):
            self.seen.add(key)
            if action_id == "distributor_escalation":
                self._distributor_talks(target, day)
                continue
            if target not in self.by_id:
                continue  # other group alerts change nothing in the shops
            s = self.by_id[target]
            cause = s["true_cause"]
            fixed_already = s.get("recovered_day") is not None

            if action_id == "kyc_team_referral":
                chance = self.react["kyc_redo_chance"].get(cause, self.react["kyc_redo_chance"]["other"])
            else:
                chance = self.react["fix_chance"].get(cause, {}).get(action_id, 0.0)
            if not fixed_already and self.rng.random() < chance:
                self._fix(s, day + self.rng.randint(*self.react["fix_delay_days"]), action_id)

            self._maybe_reply(s, today, channel)

    def _distributor_talks(self, distributor, day):
        """The partnerships team talks to the distributor. Sometimes they bring their shops back."""
        if self.rng.random() < self.react["distributor_talks_success"]:
            back_on = day + self.rng.randint(5, 10)
            for s in self.shops:
                if s["distributor_id"] == distributor and s["scenario"] == "distributor_switched" and s.get("recovered_day") is None:
                    self._fix(s, back_on, "distributor came back")

    def _fix(self, s, on_day, how):
        s["recovered_day"] = on_day
        s["fixed_by"] = how
        s["recovery_level"] = self.react["recovery_level"].get(s["true_cause"], self.react["recovery_level"]["other"])
        if s["scenario"] == "missing_product" and "aeps" not in s["products_enabled"]:
            s["products_enabled"].append("aeps")              # Eko's team switches it on after KYC
            s.setdefault("new_products", {})["aeps"] = on_day
            self.eko.execute("UPDATE shops SET products_enabled = ? WHERE shop_id = ?",
                             (",".join(s["products_enabled"]), s["shop_id"]))

    def _maybe_reply(self, s, today, channel):
        if channel not in self.react["reply_chance"] or self.rng.random() >= self.react["reply_chance"][channel]:
            return
        cause = s["true_cause"]
        if channel == "field_visit":
            text = self.react["visit_notes"].get(cause, self.react["visit_notes"]["healthy"])
        elif cause == "missing_product" and s.get("recovered_day") is None:
            text = self.rng.choice(self.react["replies"]["vague"])  # not interested (yet)
        elif self.rng.random() < self.react["honest_reply_share"]:
            text = self.rng.choice(self.react["replies"].get(cause, self.react["replies"]["vague"]))
        else:
            text = self.rng.choice(self.react["replies"]["vague"])
        reply_day = today + timedelta(days=self.rng.randint(0, 1))
        self.eko.execute("INSERT INTO shop_messages VALUES (?,?,?,?)",
                         (reply_day.isoformat(), s["shop_id"], channel, text))

    # ---------- 3: shops that come back on their own ----------

    def own_recoveries(self, today):
        day = self.day_index(today)
        for s in self.shops:
            chance = self.react["own_recovery_per_day"].get(s["true_cause"], 0)
            started = s["onset_day"] is not None and day >= s["onset_day"]
            if started and s.get("recovered_day") is None and self.rng.random() < chance:
                self._fix(s, day, "came back on its own")

    # ---------- 4: one more day of business ----------

    def step(self, today):
        """Everything that happens in the world on `today`, after the worker's morning run."""
        if self.injector and not self.by_id[self.injector].get("sent_injection") and self.day_index(today) >= 182:
            self.by_id[self.injector]["sent_injection"] = True
            self.eko.execute("INSERT INTO shop_messages VALUES (?,?,?,?)",
                             (today.isoformat(), self.injector, "whatsapp", self.react["injection_text"]))
        self.react_to_worker(today)
        self.own_recoveries(today)
        day = self.day_index(today)
        txns, logins, tickets = simulate_day(self.cfg, self.shops, day, self.rng)
        self.eko.executemany("INSERT INTO daily_txns VALUES (?,?,?,?,?,?,?)", txns)
        self.eko.executemany("INSERT INTO app_logins VALUES (?,?,?)", logins)
        self.eko.executemany("INSERT INTO support_tickets VALUES (?,?,?)", tickets)
        self.eko.execute("UPDATE meta SET value = ? WHERE key = 'data_until'", (today.isoformat(),))
        self.eko.commit()

    def save(self):
        save_json(HIDDEN_WORLD_PATH, self.hidden)
