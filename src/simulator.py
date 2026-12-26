"""
simulator.py - makes a fake network of shops and six months of their history.

Why fake data: Eko asked for synthetic or anonymised data. A simulator also gives
us something real data never does: the right answer for every shop, so we can
check whether the worker's diagnosis is correct.

It writes two things:
  data/eko_sim.db         What Eko could see: shop profiles, daily transactions,
                          app logins and support tickets. The worker reads ONLY this.
  data/hidden_world.json  Why each shop behaves as it does (its hidden "true cause").
                          Only the simulator and the evals/ scripts read it.

Money is stored as whole paise (integers), the same rule Eko's own code uses,
so totals never have rounding errors.

Run from the project folder:  python -m src.simulator
"""

import math
import random
import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta

from src.common import (CONFIG_DIR, DB_PATH, HIDDEN_WORLD_PATH, PRODUCTS,
                        load_json, rupees, save_json)

# Stories where the shop stops transacting completely from its "onset" day.
STOP_SCENARIOS = {"distributor_switched", "fee_burden", "personal_reason", "long_dormant"}
SHOP_TYPES = ["kirana", "mobile_shop", "cyber_cafe", "pharmacy", "csp_kiosk"]

# Hidden story -> the true cause we will later score the worker against.
TRUE_CAUSE = {
    "healthy_growing": "healthy",
    "stable": "healthy",
    "competitor_incentive": "competitor_incentive",
    "distributor_switched": "distributor_switched",
    "device_problem": "device_problem",
    "missing_product": "missing_product",
    "fee_burden": "fee_burden",
    "personal_reason": "personal_reason",
    "new_shop": "new_shop",
    # long_dormant shops get one of two causes, picked at random below
}


# ---------- small random helpers ----------

def poisson(rng, lam):
    """A random count with average `lam`, e.g. how many customers come in a day."""
    if lam <= 0:
        return 0
    if lam > 30:  # for large averages a bell curve is close enough and much faster
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def binomial(rng, n, p):
    """How many of `n` attempts succeed when each one succeeds with chance `p`."""
    return sum(1 for _ in range(n) if rng.random() < p)


def pick(rng, weights):
    """Pick one key from a {key: weight} dict."""
    keys = list(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys])[0]


# ---------- step 1: create the shops ----------

def build_shops(cfg, rng):
    """Create every shop: what Eko can see about it, plus its hidden behaviour."""
    start = date.fromisoformat(cfg["start_date"])
    scenarios = [name for name, n in cfg["scenario_counts"].items() for _ in range(n)]
    rng.shuffle(scenarios)

    distributors = cfg["distributors"]
    switching = cfg["switching_distributors"]
    switch_slots = [d for d in switching for _ in range(cfg["shops_per_switching_distributor"])]

    shops = []
    for i, scenario in enumerate(scenarios, start=1):
        s = {"shop_id": f"S{i:03d}", "scenario": scenario}

        # Where the shop is and which distributor (if any) brought it to Eko.
        if scenario == "distributor_switched":
            s["distributor_id"] = switch_slots.pop()
            s["district"] = distributors[s["distributor_id"]]
        else:
            if scenario == "missing_product":
                s["district"] = rng.choice(cfg["missing_product_districts"])
            else:
                s["district"] = pick(rng, {d: v["weight"] for d, v in cfg["districts"].items()})
            local = [d for d, home in distributors.items() if home == s["district"]]
            s["distributor_id"] = rng.choice(local) if local and rng.random() < 0.6 else None

        district_cfg = cfg["districts"][s["district"]]
        s["area_type"] = "rural" if scenario == "missing_product" else pick(rng, district_cfg["area_mix"])
        s["segment"] = "small" if scenario == "fee_burden" else pick(rng, cfg["segment_weights"])
        s["shop_type"] = rng.choice(SHOP_TYPES)

        # Plan: most shops are on the free plan; some pay a monthly fee.
        paid = scenario == "fee_burden" or rng.random() < cfg["paid_plan_chance"][s["segment"]]
        s["plan"] = "paid_monthly" if paid else "free"

        # Which products the shop has switched on.
        products = list(PRODUCTS)
        if scenario == "missing_product":
            products.remove("aeps")
        else:
            if rng.random() < 0.10:
                products.remove("bbps")
            if rng.random() < 0.08:
                products.remove("recharge")
        s["products_enabled"] = products

        # Joining day as an index from the start of our data (negative = joined earlier).
        s["join_day"] = rng.randint(168, 172) if scenario == "new_shop" else -rng.randint(60, 900)
        s["joined_on"] = (start + timedelta(days=s["join_day"])).isoformat()

        if s["district"] == "Ludhiana":
            s["preferred_language"] = rng.choice(["hindi", "punjabi"])
        else:
            s["preferred_language"] = "punjabi" if rng.random() < 0.85 else "hindi"
        s["whatsapp_status"] = pick(rng, {"consented": 0.85, "no_consent": 0.11, "opted_out": 0.04})

        # Hidden behaviour: daily demand per product, failure rates, logins.
        size = cfg["segment_size"][s["segment"]]
        s["rates"] = {}
        for p in PRODUCTS:
            rate = cfg["base_daily_txns"][s["area_type"]][p] * size * rng.uniform(0.8, 1.25)
            if p == "dmt":
                rate *= district_cfg.get("dmt_boost", 1.0)
            s["rates"][p] = round(rate, 3)
        s["fail"] = dict(cfg["normal_failure_rate"])
        s["login_rate"] = round(rng.uniform(1.2, 3.0), 2)

        # Hidden story details.
        s["onset_day"] = None
        if scenario == "healthy_growing":
            s["monthly_growth"] = round(rng.uniform(0.03, 0.08), 3)
        elif scenario == "competitor_incentive":
            s["onset_day"] = rng.randint(120, 160)
            s["floor"] = round(rng.uniform(0.3, 0.5), 2)
        elif scenario == "distributor_switched":
            s["onset_day"] = switching[s["distributor_id"]] + rng.randint(0, 6)
        elif scenario == "device_problem":
            s["onset_day"] = rng.randint(158, 172)
            s["fail_after"] = round(rng.uniform(0.4, 0.6), 2)
        elif scenario == "fee_burden":
            s["onset_day"] = rng.randint(140, 165)
        elif scenario == "personal_reason":
            s["onset_day"] = rng.randint(150, 172)
        elif scenario == "long_dormant":
            s["onset_day"] = rng.randint(90, 145)
        elif scenario.startswith("field:"):
            # A cause from the field notes that the worker was never built for (config/field_world.json).
            f = cfg["field_causes"][scenario[len("field:"):]]
            first, last = f.get("onset_days_before_end", [6, 20])
            s["onset_day"] = cfg["history_days"] - rng.randint(first, last)
            s["field"] = {k: f[k] for k in ("products_after_onset", "failure_after_onset", "logins_after_onset",
                                            "aeps_rush_multiplier", "sunday_multiplier") if k in f}
            for p, m in f.get("rates_multiplier", {}).items():
                s["rates"][p] = round(s["rates"][p] * m, 3)
            for p in f.get("needs_products", []):
                if p not in s["products_enabled"]:
                    s["products_enabled"].append(p)

        # The fee-burden shop stops on its plan renewal day.
        s["plan_renewal_day"] = None
        if s["plan"] == "paid_monthly":
            if scenario == "fee_burden":
                s["plan_renewal_day"] = (start + timedelta(days=s["onset_day"])).day
            else:
                s["plan_renewal_day"] = rng.randint(1, 28)

        if scenario == "long_dormant":
            s["true_cause"] = rng.choice(["personal_reason", "switched_platform"])
        elif scenario.startswith("field:"):
            s["true_cause"] = scenario[len("field:"):]
        else:
            s["true_cause"] = TRUE_CAUSE[scenario]
        shops.append(s)
    return shops


# ---------- step 2: how each shop behaves on a given day ----------

def recovered(s, day):
    """True once the shop's problem has been fixed (set by world.py in the 30-day test)."""
    return s.get("recovered_day") is not None and day >= s["recovered_day"]


def scenario_factor(s, day, product):
    """Multiplier on normal demand, based on the shop's hidden story."""
    onset = s["onset_day"]
    ramp = 1.0
    if product in s.get("new_products", {}):  # a product switched on during the test starts slowly
        ramp = min(1.0, 0.3 + 0.7 * (day - s["new_products"][product]) / 30)
    if s["scenario"] == "healthy_growing":
        return ramp * (1 + s["monthly_growth"]) ** (day / 30)
    if recovered(s, day):
        return ramp * s.get("recovery_level", 1.0)
    if onset is None or day < onset:
        return ramp
    if s["scenario"] == "competitor_incentive":
        # Money transfers and withdrawals slowly move to a rival app over ~25 days.
        floor = s["floor"] if product in ("aeps", "dmt") else 0.8
        progress = min(1.0, (day - onset) / 25)
        return 1 - (1 - floor) * progress
    if s["scenario"] in STOP_SCENARIOS:
        return 0.0
    if s["scenario"] == "device_problem" and product == "aeps":
        return 0.85  # some customers give up and go elsewhere
    if "field" in s:
        return ramp * s["field"].get("products_after_onset", {}).get(product, 1.0)
    return 1.0


def failure_rate(s, day, product):
    if s["scenario"] == "device_problem" and product == "aeps" and day >= s["onset_day"] and not recovered(s, day):
        return s["fail_after"]  # the fingerprint scanner keeps failing
    field_fail = s.get("field", {}).get("failure_after_onset", {})
    if product in field_fail and day >= s["onset_day"] and not recovered(s, day):
        return field_fail[product]
    return s["fail"][product]


def login_rate(s, day):
    onset = s["onset_day"]
    if recovered(s, day):
        return s["login_rate"]
    if s["scenario"] in STOP_SCENARIOS and onset is not None and day >= onset + 2:
        return 0.02  # almost never opens the app any more
    rate = s["login_rate"]
    if s["scenario"] == "competitor_incentive" and onset is not None and day >= onset:
        rate *= 0.85  # still opens the app, but does less on it
    if "field" in s and onset is not None and day >= onset:
        rate *= s["field"].get("logins_after_onset", 1.0)
    return rate


def tickets_today(s, day, rng):
    """Support tickets the shop raises today (codes only, no free text)."""
    onset = s["onset_day"]
    if recovered(s, day):
        onset = None  # problem fixed: no more problem-related tickets
    stopped = s["scenario"] in STOP_SCENARIOS and onset is not None and day >= onset
    codes = []
    if not stopped and rng.random() < 0.003:
        codes.append("SETTLEMENT_DELAY")
    if onset is not None and day >= onset:
        if s["scenario"] == "device_problem" and rng.random() < 0.3:
            codes.append("DEVICE_ERROR")
        if s["scenario"] == "competitor_incentive" and rng.random() < 0.04:
            codes.append("COMMISSION_QUERY")
    if s["scenario"] == "fee_burden" and onset is not None and onset - 10 <= day < onset and rng.random() < 0.15:
        codes.append("PLAN_FEE_QUERY")
    return codes


def commission_paise(product_cfg, success, value_paise):
    if "commission_per_txn_rupees" in product_cfg:
        return success * product_cfg["commission_per_txn_rupees"] * 100
    return round(value_paise * product_cfg["commission_percent"] / 100)


# ---------- step 3: run every day for every shop ----------

def simulate_day(cfg, shops, day, rng):
    """One day of business for every shop. Returns that day's (txns, logins, tickets)."""
    start = date.fromisoformat(cfg["start_date"])
    area, outage = cfg["area_event"], cfg["data_outage"]
    today = start + timedelta(days=day)
    sunday = today.weekday() == 6
    weekday = 0.55 if sunday else 1.0                 # Sundays are quiet
    month_start = today.day <= 10                     # pensions and benefits arrive early in the month
    sunday_by_product = cfg.get("calendar", {}).get("sunday_multiplier", {})  # the field world changes this
    txns, logins, tickets = [], [], []

    for s in shops:
        if day < s["join_day"]:
            continue
        in_outage = s["district"] == outage["district"] and day in outage["days"]
        in_area_event = (s["district"] == area["district"] and day >= area["from_day"]
                         and day <= area.get("to_day", 10 ** 6))
        area_mult = area["multiplier"] if in_area_event else 1.0

        field = s.get("field", {})
        for p in s["products_enabled"]:
            day_mult = weekday
            if sunday:
                day_mult = field.get("sunday_multiplier", {}).get(p, sunday_by_product.get(p, weekday))
            demand = s["rates"][p] * day_mult * area_mult * scenario_factor(s, day, p)
            if p == "aeps":
                demand *= field.get("aeps_rush_multiplier", 1.3) if month_start else 0.9
            fail = failure_rate(s, day, p)
            attempts = poisson(rng, demand / (1 - fail))
            success = binomial(rng, attempts, 1 - fail)
            if attempts == 0 or in_outage:
                continue  # no row: either no business, or the data never arrived
            ticket = cfg["products"][p]["avg_ticket_rupees"]
            value = round(success * ticket * rng.uniform(0.85, 1.15) * 100)
            comm = commission_paise(cfg["products"][p], success, value)
            txns.append((today.isoformat(), s["shop_id"], p, attempts, success, value, comm))

        # App logins come from a different system, so they still arrive during the outage.
        sessions = poisson(rng, login_rate(s, day) * weekday)
        if sessions:
            logins.append((today.isoformat(), s["shop_id"], sessions))
        for code in tickets_today(s, day, rng):
            tickets.append((today.isoformat(), s["shop_id"], code))
    return txns, logins, tickets


def simulate(cfg, shops, rng):
    """The first six months of history, one day at a time."""
    txns, logins, tickets = [], [], []
    for day in range(cfg["history_days"]):
        t, l, k = simulate_day(cfg, shops, day, rng)
        txns += t
        logins += l
        tickets += k
    return txns, logins, tickets


# ---------- step 4: save what Eko can see, and the hidden truth separately ----------

SCHEMA = """
CREATE TABLE shops (
    shop_id TEXT PRIMARY KEY, district TEXT, area_type TEXT, shop_type TEXT,
    joined_on TEXT, distributor_id TEXT, plan TEXT, plan_fee_paise INTEGER,
    plan_renewal_day INTEGER, products_enabled TEXT, preferred_language TEXT,
    whatsapp_status TEXT
);
CREATE TABLE daily_txns (
    date TEXT, shop_id TEXT, product TEXT, attempts INTEGER, success INTEGER,
    value_paise INTEGER, commission_paise INTEGER
);
CREATE TABLE app_logins (date TEXT, shop_id TEXT, sessions INTEGER);
CREATE TABLE support_tickets (date TEXT, shop_id TEXT, code TEXT);
CREATE TABLE shop_messages (date TEXT, shop_id TEXT, channel TEXT, text TEXT);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX idx_txn_shop ON daily_txns (shop_id, date);
"""


def field_messages(cfg, shops, rng):
    """What field-cause shops write to Eko, in the words shop owners used in the field."""
    start = date.fromisoformat(cfg["start_date"])
    out = []
    for s in shops:
        if "field" not in s:
            continue
        f = cfg["field_causes"][s["true_cause"]]
        if f.get("says") and rng.random() < f.get("says_chance", 0.5):
            # Sent in the last month (or since the problem began, if that is later).
            day = rng.randint(max(s["onset_day"] + 1, cfg["history_days"] - 30), cfg["history_days"] - 1)
            text = rng.choice(f["says"])
            s["said"] = text
            out.append(((start + timedelta(days=day)).isoformat(), s["shop_id"], "whatsapp", text))
    return out


def save_database(cfg, shops, txns, logins, tickets, messages=()):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    fee = cfg["paid_plan_fee_rupees"] * 100
    conn.executemany(
        "INSERT INTO shops VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [(s["shop_id"], s["district"], s["area_type"], s["shop_type"], s["joined_on"],
          s["distributor_id"], s["plan"], fee if s["plan"] == "paid_monthly" else 0,
          s["plan_renewal_day"], ",".join(s["products_enabled"]), s["preferred_language"],
          s["whatsapp_status"]) for s in shops])
    conn.executemany("INSERT INTO daily_txns VALUES (?,?,?,?,?,?,?)", txns)
    conn.executemany("INSERT INTO app_logins VALUES (?,?,?)", logins)
    conn.executemany("INSERT INTO support_tickets VALUES (?,?,?)", tickets)
    conn.executemany("INSERT INTO shop_messages VALUES (?,?,?,?)", messages)
    start = date.fromisoformat(cfg["start_date"])
    last_day = start + timedelta(days=cfg["history_days"] - 1)
    conn.executemany("INSERT INTO meta VALUES (?,?)",
                     [("data_start", start.isoformat()), ("data_until", last_day.isoformat())])
    conn.commit()
    conn.close()


def save_hidden_world(cfg, shops):
    start = date.fromisoformat(cfg["start_date"])
    for s in shops:
        s["onset_date"] = (start + timedelta(days=s["onset_day"])).isoformat() if s["onset_day"] is not None else None
    save_json(HIDDEN_WORLD_PATH, {
        "_warning": "Hidden truth. The worker must never read this file. Only evals/ use it.",
        "start_date": cfg["start_date"],
        "history_end": (start + timedelta(days=cfg["history_days"] - 1)).isoformat(),
        "area_event": cfg["area_event"],
        "data_outage": cfg["data_outage"],
        "switching_distributors": cfg["switching_distributors"],
        "shops": shops,
    })


def print_summary(cfg, shops, txns, logins, tickets):
    start = date.fromisoformat(cfg["start_date"])
    last30_from = (start + timedelta(days=cfg["history_days"] - 30)).isoformat()
    month = defaultdict(int)
    for d, sid, _p, _a, _s, _v, comm in txns:
        if d >= last30_from:
            month[sid] += comm
    print(f"Shops: {len(shops)}   transaction rows: {len(txns):,}   login rows: {len(logins):,}   tickets: {len(tickets)}")
    print("Shops per district:", dict(Counter(s["district"] for s in shops)))
    print("Hidden stories:", dict(Counter(s["scenario"] for s in shops)))
    print("Typical monthly commission of healthy shops (last 30 days):")
    for seg in ("small", "medium", "large"):
        values = sorted(month[s["shop_id"]] for s in shops if s["segment"] == seg and s["true_cause"] == "healthy")
        if values:
            print(f"  {seg:<7} median {rupees(values[len(values) // 2])}")
    print(f"Saved {DB_PATH.name} (what the worker sees) and {HIDDEN_WORLD_PATH.name} (hidden truth).")


def main(quiet=False, cfg=None):
    """`cfg`: a changed copy of config/simulation.json, e.g. with the field-test shops added."""
    cfg = cfg or load_json(CONFIG_DIR / "simulation.json")
    rng = random.Random(cfg["seed"])  # same seed -> same data every run
    shops = build_shops(cfg, rng)
    txns, logins, tickets = simulate(cfg, shops, rng)
    messages = field_messages(cfg, shops, rng) if cfg.get("field_causes") else []
    save_database(cfg, shops, txns, logins, tickets, messages)
    save_hidden_world(cfg, shops)
    if not quiet:
        print_summary(cfg, shops, txns, logins, tickets)


if __name__ == "__main__":
    main()
