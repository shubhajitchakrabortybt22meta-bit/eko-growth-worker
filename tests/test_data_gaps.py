"""
Tests for missing-data days. Found on 23 Dec: three days of missing data in Gurdaspur were
counted as zero earnings, so two weeks later the worker told the regional team that
Gurdaspur was slowing down. Missing days must be left out, not counted as zero.

Run:  python -m unittest discover tests -v
"""

import unittest
from collections import defaultdict
from datetime import date, timedelta

from src.detect import find_area_dips, find_data_gaps, shop_features

START = date(2026, 8, 1)
DAYS = 140
AS_OF = START + timedelta(days=DAYS)
RULES = {"outage_min_shops": 5, "data_gap_min_share": 0.8, "area_dip_ratio": 0.75, "area_dip_network_min": 0.9}
PER_DAY = 1000  # paise a shop earns on a normal day


def make_world(gap_days=(), gap_district="Gurdaspur", quiet_shops=0):
    """Two districts of 8 shops each. Every shop opens the app and earns every day, except:
    on `gap_days` the data for `gap_district` is missing, and `quiet_shops` shops in that
    district really stop for the last 10 days (a real problem, not missing data)."""
    data = {
        "shops": {}, "tickets": defaultdict(list), "aeps": defaultdict(dict),
        "daily": defaultdict(lambda: defaultdict(int)),
        "by_product": defaultdict(lambda: defaultdict(lambda: defaultdict(int))),
        "logins": defaultdict(lambda: defaultdict(int)),
        "data_start": START, "data_until": AS_OF - timedelta(days=1),
    }
    for district in (gap_district, "Ludhiana"):
        for i in range(8):
            sid = f"{district[:3]}{i}"
            data["shops"][sid] = {"shop_id": sid, "district": district, "joined_on": "2026-01-01", "products": ["aeps"]}
            really_quiet = district == gap_district and i < quiet_shops
            for k in range(DAYS):
                day = START + timedelta(days=k)
                data["logins"][sid][day] = 2
                if district == gap_district and day in gap_days:
                    continue  # data missing
                if really_quiet and day >= AS_OF - timedelta(days=10):
                    continue  # the shop really stopped
                data["daily"][sid][day] = PER_DAY
                data["by_product"][sid]["aeps"][day] = PER_DAY
    return data


class DataGapTests(unittest.TestCase):
    def test_finds_exactly_the_missing_days(self):
        missing = {AS_OF - timedelta(days=k) for k in (10, 11, 12)}
        data = make_world(missing)
        gaps = find_data_gaps(data, data["shops"], RULES, AS_OF)
        self.assertEqual(gaps, {"Gurdaspur": missing})

    def test_a_few_shops_really_stopping_is_not_missing_data(self):
        data = make_world(quiet_shops=2)  # 2 of 8 shops stop: 25% silent, a real problem
        self.assertEqual(find_data_gaps(data, data["shops"], RULES, AS_OF), {})

    def test_missing_days_dont_look_like_a_drop(self):
        missing = {AS_OF - timedelta(days=k) for k in (10, 11, 12)}
        data = make_world(missing)
        gaps = find_data_gaps(data, data["shops"], RULES, AS_OF)
        shop = data["shops"]["Gur0"]
        with_fix = shop_features(shop, data, AS_OF, gaps["Gurdaspur"])
        self.assertEqual(with_fix["earn_last14"], 14 * PER_DAY)
        self.assertEqual(with_fix["earn_last30"], 30 * PER_DAY)
        without_fix = shop_features(shop, data, AS_OF)
        self.assertEqual(without_fix["earn_last14"], 11 * PER_DAY)  # the old behaviour: looks like a 21% drop

    def test_no_false_area_dip_after_an_old_outage(self):
        missing = {AS_OF - timedelta(days=k) for k in (10, 11, 12, 13)}
        data = make_world(missing)
        gaps = find_data_gaps(data, data["shops"], RULES, AS_OF)
        fixed = {sid: shop_features(s, data, AS_OF, gaps.get(s["district"], frozenset()))
                 for sid, s in data["shops"].items()}
        self.assertEqual(find_area_dips(fixed, data["shops"], RULES, skip_districts=set()), {})
        # The old behaviour: 4 missing days out of 14 looked like a district-wide slowdown.
        old = {sid: shop_features(s, data, AS_OF) for sid, s in data["shops"].items()}
        self.assertIn("Gurdaspur", find_area_dips(old, data["shops"], RULES, skip_districts=set()))

    def test_logins_are_not_scaled(self):
        missing = {AS_OF - timedelta(days=k) for k in (3, 4, 5)}
        data = make_world(missing)
        gaps = find_data_gaps(data, data["shops"], RULES, AS_OF)
        f = shop_features(data["shops"]["Gur0"], data, AS_OF, gaps["Gurdaspur"])
        self.assertEqual(f["logins_last14"], 28)  # 2 a day, all 14 days: logins still arrived


if __name__ == "__main__":
    unittest.main()
