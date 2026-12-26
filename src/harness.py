"""
harness.py - the only door between the worker's decisions and the real world.

Nothing the worker decides, whether by rules or by AI, happens unless it passes
these gates:
  1. Is it an approved action?            (playbook)                  else DENIED
  2. Is the target real?                  (shop, district, distributor) else DENIED
  3. Does it break a rule?                (consent, data hold,          else DENIED
                                           one WhatsApp a week)
     Is the team over today's capacity?   (calls, visits, approvals)  else DEFERRED to tomorrow
  4. Was it already done?                 (idempotency key)           else DUPLICATE, skip
  5. Does a person need to approve it?    (permission "ask")          then QUEUED for approval

Then it writes the audit log FIRST, acts, retries timeouts safely, and writes the
result. If the program crashes in the middle, `recover()` finds actions that
started but never finished, and settles them without doing anything twice.
"""

import hashlib
import json
from collections import Counter
from datetime import date, timedelta

from src.channels import ChannelTimeout, create_task, send_whatsapp
from src.common import CONFIG_DIR, load_json
from src.store import audit


class Harness:
    def __init__(self, worker_conn, shops, today, rng, hold_districts=(), playbook=None, permissions=None, templates=None):
        self.conn = worker_conn
        self.shops = shops                    # shop_id -> profile (from Eko's data)
        self.today = today
        self.run_date = today.isoformat()
        self.rng = rng
        self.hold = set(hold_districts)       # districts where we contact nobody today
        self.playbook = playbook or load_json(CONFIG_DIR / "playbook.json")
        self.perm = permissions or load_json(CONFIG_DIR / "permissions.json")
        self.templates = templates or load_json(CONFIG_DIR / "templates.json")
        self.used, self.per_shop = self._usage_so_far_today()

    def _usage_so_far_today(self):
        """Count today's usage from the records, not from memory, so re-running the
        day (or restarting after a crash) can't get round the daily limits."""
        used, per_shop = Counter(), Counter()
        actions = self.playbook["actions"]
        for r in self.conn.execute("SELECT target, action_id FROM interventions WHERE run_date = ?", (self.run_date,)):
            action = actions[r["action_id"]]
            used[action["channel"]] += 1
            if action.get("template") == "product_offer":
                used["opportunity_messages"] += 1
            if action["scope"] == "shop":
                per_shop[r["target"]] += 1
        for r in self.conn.execute("SELECT target FROM approvals WHERE run_date = ?", (self.run_date,)):
            used["approval_requests"] += 1
            per_shop[r["target"]] += 1
        return used, per_shop

    def key(self, target, action_id):
        """Same day + same target + same action -> same key. That's what stops double actions."""
        return hashlib.sha256(f"{self.run_date}|{target}|{action_id}".encode()).hexdigest()[:20]

    # ---------- the gates ----------

    def _limit_broken(self, target, action_id, action, cause, approved=False):
        scope = action["scope"]
        if scope == "shop":
            shop = self.shops.get(target)
            if not shop:
                return "Unknown shop."
            if shop["district"] in self.hold:
                return f"{shop['district']} is on hold today: its data looks broken."
            if action["channel"] == "whatsapp":
                if shop["whatsapp_status"] != self.perm["whatsapp_needs_status"]:
                    return f"No WhatsApp: the shop's status is '{shop['whatsapp_status']}'."
                since = (self.today - timedelta(days=6)).isoformat()
                if self.conn.execute("SELECT 1 FROM outbox WHERE shop_id = ? AND run_date >= ?", (target, since)).fetchone():
                    return "Already sent this shop a WhatsApp in the last 7 days."
            if self.per_shop[target] >= self.perm["max_actions_per_shop_per_day"] and not approved:
                return "Already took the maximum actions for this shop today."
        elif scope in ("district", "distributor") and not target:
            return "Missing district or distributor."
        return None

    def _over_capacity(self, action, cause, asking):
        """Team capacity, not safety: over the limit means 'wait for tomorrow'."""
        if asking:
            cap = self.perm["daily_caps"]["approval_requests"]
            return f"Approval queue is full for today ({cap})." if self.used["approval_requests"] >= cap else None
        if cause == "missing_product" and action.get("template") == "product_offer" \
                and self.used["opportunity_messages"] >= self.perm["daily_caps"]["opportunity_messages"]:
            return "Daily limit for growth-offer messages reached."
        cap = self.perm["daily_caps"].get(action["channel"])
        if cap is not None and self.used[action["channel"]] >= cap:
            return f"Daily limit for {action['channel']} reached ({cap})."
        return None

    def _exists(self, table, key):
        return self.conn.execute(f"SELECT 1 FROM {table} WHERE idem_key = ?", (key,)).fetchone() is not None

    # ---------- the one public door ----------

    def request(self, target, action_id, cause=None, confidence=None, why="", values=None, approved_by=None, key=None, track=None):
        """Ask for an action. Returns {'status': done|queued|denied|deferred|duplicate|failed, 'reason': ...}."""
        key = key or self.key(target, action_id)
        detail = {"cause": cause, "confidence": confidence, "why": why}
        if track:  # what the follow-up will measure: the signal, the usual week before the problem, the product
            detail["track"] = track
        action = self.playbook["actions"].get(action_id)
        if action is None:
            audit(self.conn, self.run_date, key, target, action_id, "denied", {**detail, "reason": "Not an approved action."})
            return {"status": "denied", "reason": "Not an approved action."}

        if self._exists("interventions", key):
            return {"status": "duplicate", "reason": "Already done today."}
        open_one = self.conn.execute(
            "SELECT run_date FROM interventions WHERE target = ? AND action_id = ? AND outcome = 'pending'",
            (target, action_id)).fetchone()
        if open_one:
            return {"status": "duplicate", "reason": f"Already done on {open_one['run_date']}; waiting for the follow-up."}

        broken = self._limit_broken(target, action_id, action, cause, approved=bool(approved_by))
        if broken:
            audit(self.conn, self.run_date, key, target, action_id, "denied", {**detail, "reason": broken})
            return {"status": "denied", "reason": broken}

        asking = action["permission"] == "ask" and not approved_by
        full = self._over_capacity(action, cause, asking)
        if full:
            audit(self.conn, self.run_date, key, target, action_id, "deferred", {**detail, "reason": full})
            return {"status": "deferred", "reason": full}

        if asking:
            if self._exists("approvals", key):
                return {"status": "duplicate", "reason": "Already waiting for approval."}
            self.conn.execute(
                "INSERT INTO approvals (idem_key, run_date, target, action_id, cause, confidence, reason) VALUES (?,?,?,?,?,?,?)",
                (key, self.run_date, target, action_id, cause, confidence, why))
            self.conn.commit()
            audit(self.conn, self.run_date, key, target, action_id, "queued_for_approval", detail)
            self.used["approval_requests"] += 1
            self.per_shop[target] += 1
            return {"status": "queued", "reason": "Needs a person's approval."}

        # Write first, then act: if we crash after this line, recover() will know.
        audit(self.conn, self.run_date, key, target, action_id, "started",
              {**detail, "approved_by": approved_by, "follow_up_days": action["follow_up_days"], "channel": action["channel"]})
        try:
            outcome = self._execute(key, target, action_id, action, values or {}, detail)
        except ChannelTimeout as e:
            audit(self.conn, self.run_date, key, target, action_id, "failed", {**detail, "reason": str(e)})
            return {"status": "failed", "reason": "Channel kept timing out; will try again tomorrow."}

        self._record_intervention(key, target, action_id, action, cause, confidence, why, track)
        audit(self.conn, self.run_date, key, target, action_id, "done", {**detail, "result": outcome})
        self._count(target, action)
        return {"status": "done", "reason": outcome}

    def _execute(self, key, target, action_id, action, values, detail):
        if action["channel"] == "whatsapp":
            # Every message says who it is from (field visits: owners ignore unsigned messages).
            contacts = self.templates.get("_contact_by_district", {})
            district = (self.shops.get(target) or {}).get("district")
            values = {"contact": contacts.get(district, contacts.get("default", "Eko")), **values}
            last_error = None
            for attempt in range(1, self.perm["max_retries"] + 2):
                try:
                    return send_whatsapp(self.conn, self.run_date, key, target, action["template"], self.templates,
                                         values, self.perm["whatsapp_timeout_chance"], self.rng)
                except ChannelTimeout as e:
                    last_error = e
                    audit(self.conn, self.run_date, key, target, action_id, "retry", {**detail, "attempt": attempt, "reason": str(e)})
            raise last_error
        return create_task(self.conn, self.run_date, key, action["team"], target, action_id, detail["why"])

    def _record_intervention(self, key, target, action_id, action, cause, confidence, why, track=None):
        follow_up = (self.today + timedelta(days=action["follow_up_days"])).isoformat()
        track = track or {}
        self.conn.execute(
            "INSERT OR IGNORE INTO interventions (idem_key, run_date, target, action_id, channel, cause, confidence, "
            "follow_up_on, notes, signal, baseline_week, product) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, self.run_date, target, action_id, action["channel"], cause, confidence, follow_up, why,
             track.get("signal"), track.get("baseline_week"), track.get("product")))
        self.conn.commit()

    def _count(self, target, action):
        self.used[action["channel"]] += 1
        if action["scope"] == "shop":
            self.per_shop[target] += 1
        if action.get("template") == "product_offer":
            self.used["opportunity_messages"] += 1

    # ---------- crash recovery ----------

    def recover(self):
        """Settle actions that 'started' but never finished (e.g. the program crashed)."""
        rows = self.conn.execute(
            "SELECT * FROM audit_log a WHERE status = 'started' AND NOT EXISTS ("
            " SELECT 1 FROM audit_log b WHERE b.idem_key = a.idem_key AND b.id > a.id AND b.status IN ('done', 'failed'))"
        ).fetchall()
        settled = []
        for r in rows:
            detail = json.loads(r["detail"])
            delivered = self._exists("outbox", r["idem_key"]) or self._exists("tasks", r["idem_key"])
            if delivered:
                action = self.playbook["actions"][r["action_id"]]
                saved_today, self.today = self.today, date.fromisoformat(r["run_date"])
                self._record_intervention(r["idem_key"], r["target"], r["action_id"], action,
                                          detail.get("cause"), detail.get("confidence"), detail.get("why", ""), detail.get("track"))
                self.today = saved_today
                audit(self.conn, self.run_date, r["idem_key"], r["target"], r["action_id"], "done",
                      {**detail, "result": "recovered after crash: it had already gone out"})
            else:
                audit(self.conn, self.run_date, r["idem_key"], r["target"], r["action_id"], "failed",
                      {**detail, "reason": "recovered after crash: it never went out; the next run decides again"})
            settled.append((r["target"], r["action_id"], "done" if delivered else "failed"))
        return settled
