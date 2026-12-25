"""
detect.py - the worker's first job each morning: find the shops that need attention.

This step is plain rules, no AI. Same data in, same findings out, every time.
That follows Eko's own design: fixed rules decide who needs attention, and AI
only helps explain why and draft what to say (that comes in the next step).

Before judging any single shop, it checks three things across groups of shops:
  1. Data outage:     most shops in a district "stopped" on the same day but still
                      open the app -> the data feed broke; don't blame the shops.
  2. Area dip:        a whole district is down -> probably a local event, not each
                      shop's own problem.
  3. Distributor:     several shops of one distributor stopped within days -> the
                      distributor probably moved them to another platform.

The worker reads only data/eko_sim.db. It never reads the hidden truth.

Run:  python -m src.detect
"""

import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median

from src.common import CONFIG_DIR, DB_PATH, PRODUCTS, REPORTS_DIR, load_json, rupees, save_json

DECLINE_RULES = {"sudden_drop", "declining_month", "long_decline"}


# ---------- load what the worker can see ----------

def load_data(conn):
    conn.row_factory = sqlite3.Row
    data = {
        "shops": {},
        "daily": defaultdict(lambda: defaultdict(int)),                          # shop -> day -> commission
        "by_product": defaultdict(lambda: defaultdict(lambda: defaultdict(int))),  # shop -> product -> day -> commission
        "aeps": defaultdict(dict),                                                 # shop -> day -> (attempts, success)
        "logins": defaultdict(lambda: defaultdict(int)),                           # shop -> day -> sessions
        "tickets": defaultdict(list),                                              # shop -> [(day, code)]
    }
    for row in conn.execute("SELECT * FROM shops"):
        shop = dict(row)
        shop["products"] = shop["products_enabled"].split(",")
        data["shops"][shop["shop_id"]] = shop
    for row in conn.execute("SELECT * FROM daily_txns"):
        day = date.fromisoformat(row["date"])
        data["daily"][row["shop_id"]][day] += row["commission_paise"]
        data["by_product"][row["shop_id"]][row["product"]][day] += row["commission_paise"]
        if row["product"] == "aeps":
            data["aeps"][row["shop_id"]][day] = (row["attempts"], row["success"])
    for row in conn.execute("SELECT * FROM app_logins"):
        data["logins"][row["shop_id"]][date.fromisoformat(row["date"])] += row["sessions"]
    for row in conn.execute("SELECT * FROM support_tickets"):
        data["tickets"][row["shop_id"]].append((date.fromisoformat(row["date"]), row["code"]))
    meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
    data["data_start"] = date.fromisoformat(meta["data_start"])
    data["data_until"] = date.fromisoformat(meta["data_until"])
    return data


# ---------- facts about one shop ----------

def shop_features(shop, data, as_of, gaps=frozenset()):
    """`gaps`: days when this shop's district had no transaction data (see find_data_gaps).
    Those days are left out of the money windows, and the window is scaled back to full
    length, so missing data never looks like a drop."""
    sid = shop["shop_id"]
    daily = data["daily"].get(sid, {})
    logins = data["logins"].get(sid, {})
    first_day = max(date.fromisoformat(shop["joined_on"]), data["data_start"])
    history_days = (as_of - first_day).days

    def total(first, last, series=daily, skip_gaps=True):
        """Sum of a daily series from `first` to `last` days before today (1 = yesterday)."""
        days = [as_of - timedelta(days=k) for k in range(first, last + 1)]
        if skip_gaps and gaps:
            kept = [d for d in days if d not in gaps]
            if not kept:
                return 0
            return round(sum(series.get(d, 0) for d in kept) * len(days) / len(kept))
        return sum(series.get(d, 0) for d in days)

    active_days = sorted(d for d, paise in daily.items() if paise > 0)
    last_txn = active_days[-1] if active_days else None
    days_since = (as_of - last_txn).days if last_txn else history_days

    # How regular the shop was in the 4 weeks before its last transaction.
    regular_share = 0.0
    if last_txn:
        window = [last_txn - timedelta(days=k) for k in range(28)]
        window = [d for d in window if d >= first_day and d not in gaps]
        if window:
            regular_share = sum(1 for d in window if daily.get(d, 0) > 0) / len(window)

    aeps = data["aeps"].get(sid, {})
    last7 = [aeps.get(as_of - timedelta(days=k), (0, 0)) for k in range(1, 8)]
    week_before = [aeps.get(as_of - timedelta(days=k), (0, 0)) for k in range(8, 15)]

    return {
        "shop_id": sid,
        "history_days": history_days,
        "last_txn": last_txn,
        "days_since_txn": days_since,
        "regular_share": round(regular_share, 2),
        "earn_last7": total(1, 7),
        "earn_prev28": total(8, 35),          # the 4 weeks before last week
        "earn_last14": total(1, 14),
        "earn_prev28_b": total(15, 42),       # the 4 weeks before the last 2 weeks
        "earn_last30": total(1, 30),
        "earn_prev30": total(31, 60),
        "earn_3m_ago": total(91, 120),        # the same 30 days, three months earlier
        "aeps_attempts_7d": sum(a for a, _ in last7),
        "aeps_success_7d": sum(s for _, s in last7),
        "aeps_attempts_prev7": sum(a for a, _ in week_before),
        "aeps_success_prev7": sum(s for _, s in week_before),
        "logins_since_last_txn": total(1, days_since - 1, logins, skip_gaps=False) if days_since >= 2 else 0,
        "logins_last14": total(1, 14, logins, skip_gaps=False),
        "logins_prev28": total(15, 42, logins, skip_gaps=False),
        "by_product_30": {p: total(1, 30, data["by_product"].get(sid, {}).get(p, {})) for p in PRODUCTS},
        "tickets_30d": [code for d, code in data["tickets"].get(sid, []) if (as_of - d).days <= 30],
    }


# ---------- checks across groups of shops ----------

def find_data_gaps(data, shops, rules, as_of, lookback=125):
    """Days when a district's transaction data didn't arrive: nearly every shop that opened
    the app that day shows no transactions at all. On a normal day at most about a quarter
    do. These days are treated as missing, not as zero, so an old outage can't make a
    district or a shop look like it's slowing down weeks later."""
    by_district = defaultdict(list)
    for sid, shop in shops.items():
        by_district[shop["district"]].append(sid)
    min_share = rules.get("data_gap_min_share", 0.8)
    gaps = defaultdict(set)
    for k in range(1, lookback + 1):
        day = as_of - timedelta(days=k)
        if day < data["data_start"]:
            break
        for district, sids in by_district.items():
            opened = [s for s in sids if data["logins"].get(s, {}).get(day, 0) > 0]
            if len(opened) < rules["outage_min_shops"]:
                continue
            silent = sum(1 for s in opened if data["daily"].get(s, {}).get(day, 0) == 0)
            if silent / len(opened) >= min_share:
                gaps[district].add(day)
    return dict(gaps)


def find_data_outages(feats, shops, rules):
    """Most regular shops in a district stopped on the same day but still use the app
    -> the transaction data probably didn't arrive. Shopkeepers don't all quit together."""
    by_district = defaultdict(list)
    for f in feats.values():
        if f["history_days"] >= rules["min_history_days"] and f["regular_share"] >= rules["regular_shop_min_active_share"]:
            by_district[shops[f["shop_id"]]["district"]].append(f)
    outages = {}
    for district, group in by_district.items():
        quiet = [f for f in group if 2 <= f["days_since_txn"] <= 7 and f["logins_since_last_txn"] > 0]
        if not quiet:
            continue
        gap, count = Counter(f["days_since_txn"] for f in quiet).most_common(1)[0]
        if count >= rules["outage_min_shops"] and count / len(group) >= rules["outage_min_share_of_district"]:
            outages[district] = {
                "no_data_for_days": gap - 1,
                "shops_affected": sorted(f["shop_id"] for f in quiet if f["days_since_txn"] == gap),
                "regular_shops_in_district": len(group),
            }
    return outages


def find_area_dips(feats, shops, rules, skip_districts):
    """Is a whole district down? Two checks, using the middle (median) shop so a few shops
    stopping on their own can't make the whole district look bad:
      fresh dip:   last 2 weeks vs the 4 weeks before
      long dip:    last 30 days vs the same 30 days three months ago
    The long check matters: after a few weeks, a slowdown stops looking "fresh", and without
    it the worker would start blaming each shop for an area-wide problem."""
    fresh, long = defaultdict(list), defaultdict(list)
    for f in feats.values():
        district = shops[f["shop_id"]]["district"]
        if district in skip_districts or f["days_since_txn"] > 3 or f["history_days"] < 45:
            continue
        if f["earn_prev28_b"] > 0:
            fresh[district].append((f["earn_last14"] / 14) / (f["earn_prev28_b"] / 28))
        if f["earn_3m_ago"] > 0 and f["history_days"] >= 120:
            long[district].append(f["earn_last30"] / f["earn_3m_ago"])

    def dipped(ratios, district):
        here = ratios.get(district, [])
        rest = [r for d, vals in ratios.items() if d != district for r in vals]
        if len(here) < 5 or not rest:
            return None
        m_here, m_rest = median(here), median(rest)
        if m_here < rules["area_dip_ratio"] and m_rest >= rules["area_dip_network_min"]:
            return round(m_here, 2), round(m_rest, 2)
        return None

    dips = {}
    for district in set(fresh) | set(long):
        hit = dipped(fresh, district) or dipped(long, district)
        if hit:
            dips[district] = {"district_vs_before": hit[0], "rest_of_network_vs_before": hit[1]}
    return dips


def find_distributor_clusters(feats, shops, rules, outage_shops):
    """Several shops of the same distributor stopped within a few days of each other."""
    stopped = defaultdict(list)
    for f in feats.values():
        sid = f["shop_id"]
        dist = shops[sid]["distributor_id"]
        if (dist and sid not in outage_shops and f["last_txn"]
                and rules["stopped_after_days"] <= f["days_since_txn"] <= 45
                and f["regular_share"] >= rules["regular_shop_min_active_share"]):
            stopped[dist].append(f)
    clusters = {}
    for dist, group in stopped.items():
        group.sort(key=lambda f: f["last_txn"])
        best = []
        for i, first in enumerate(group):
            window = [f for f in group[i:]
                      if (f["last_txn"] - first["last_txn"]).days <= rules["distributor_cluster_window_days"]]
            if len(window) > len(best):
                best = window
        if len(best) >= rules["distributor_cluster_min_shops"]:
            clusters[dist] = {
                "stopped_shops": [f["shop_id"] for f in best],
                "shops_with_this_distributor": sum(1 for s in shops.values() if s["distributor_id"] == dist),
                "stopped_between": [best[0]["last_txn"].isoformat(), best[-1]["last_txn"].isoformat()],
            }
    return clusters


def peer_product_stats(feats, shops):
    """For each area type: what share of commission each product brings, among active
    shops that offer it, and what a typical shop earns from it in a month."""
    stats = {}
    for area in ("urban", "semi_urban", "rural"):
        active = [f for f in feats.values()
                  if shops[f["shop_id"]]["area_type"] == area and f["days_since_txn"] <= 3 and f["earn_last30"] > 0]
        stats[area] = {}
        for p in PRODUCTS:
            offering = [f for f in active if p in shops[f["shop_id"]]["products"]]
            earned = [f["by_product_30"][p] for f in offering]
            share = sum(earned) / max(1, sum(f["earn_last30"] for f in offering))
            stats[area][p] = {"share": round(share, 2), "typical_month_paise": int(median(earned)) if earned else 0}
    return stats


# ---------- rules for one shop ----------

def signal(rule, severity, says, **evidence):
    """One finding. `says` is a plain sentence; `evidence` holds the numbers behind it."""
    return {"rule": rule, "severity": severity, "says": says, "evidence": evidence}


def shop_signals(shop, f, rules, peers, outage, area_dips, clusters):
    sid, district = shop["shop_id"], shop["district"]
    if f["history_days"] < rules["min_history_days"]:
        return [signal("insufficient_data", "info",
                       f"Only {f['history_days']} days of history. Too early to judge.",
                       history_days=f["history_days"])], []
    if outage and sid in outage["shops_affected"]:
        return [signal("data_issue", "info",
                       f"No transaction data for {outage['no_data_for_days']} days, but the shop still opens "
                       f"the app, like most shops in {district}. Probably a data feed problem.",
                       days_without_data=outage["no_data_for_days"],
                       logins_since=f["logins_since_last_txn"])], ["district_data_outage"]

    context = []
    dist = shop["distributor_id"]
    if dist in clusters and sid in clusters[dist]["stopped_shops"]:
        context.append(f"distributor_cluster:{dist}")

    sig = []
    d = f["days_since_txn"]
    has_aeps = "aeps" in shop["products"]
    if d >= rules["kyc_lapse_days"] and has_aeps:
        sig.append(signal("kyc_lapsed", "critical",
                          f"No transaction for {d} days. Under RBI rules the AePS operator must redo KYC before transacting again.",
                          days_since_txn=d))
    elif d >= rules["kyc_warning_days"] and has_aeps:
        sig.append(signal("kyc_deadline_near", "critical",
                          f"No transaction for {d} days. {rules['kyc_lapse_days'] - d} days left before AePS needs fresh KYC.",
                          days_since_txn=d, days_left=rules["kyc_lapse_days"] - d))
    elif d >= rules["dormant_after_days"]:
        sig.append(signal("dormant", "high", f"No transaction for {d} days.", days_since_txn=d))
    elif d >= rules["stopped_after_days"] and f["regular_share"] >= rules["regular_shop_min_active_share"]:
        sig.append(signal("stopped_recently", "high",
                          f"Used to transact on {f['regular_share']:.0%} of days, but nothing for the last {d} days.",
                          days_since_txn=d, regular_share=f["regular_share"]))
    else:
        weekly_before = f["earn_prev28"] / 4
        if weekly_before > 0 and f["earn_last7"] < rules["sudden_drop_ratio"] * weekly_before:
            sig.append(signal("sudden_drop", "high",
                              f"Last week's commission was {f['earn_last7'] / weekly_before:.0%} of its usual week.",
                              last_week=rupees(f["earn_last7"]), usual_week=rupees(weekly_before)))
        elif f["earn_prev30"] > 0 and f["earn_last30"] < rules["monthly_decline_ratio"] * f["earn_prev30"]:
            sig.append(signal("declining_month", "medium",
                              f"Commission in the last 30 days is {f['earn_last30'] / f['earn_prev30']:.0%} of the 30 days before.",
                              last_30=rupees(f["earn_last30"]), prev_30=rupees(f["earn_prev30"])))
        elif f["earn_3m_ago"] > 0 and f["earn_last30"] < rules["long_decline_ratio"] * f["earn_3m_ago"]:
            sig.append(signal("long_decline", "medium",
                              f"Commission in the last 30 days is {f['earn_last30'] / f['earn_3m_ago']:.0%} of three months ago.",
                              last_30=rupees(f["earn_last30"]), three_months_ago=rupees(f["earn_3m_ago"])))

        # Early disengagement: still transacting, but opening the app much less than before.
        ratio = rules.get("engagement_drop_ratio")
        if ratio and not sig and f["logins_prev28"] >= 14:
            now, before = f["logins_last14"] / 14, f["logins_prev28"] / 28
            if now < ratio * before:
                sig.append(signal("engagement_drop", "medium",
                                  f"Opens the app {now:.1f} times a day now, against {before:.1f} before.",
                                  logins_per_day_now=round(now, 1), logins_per_day_before=round(before, 1)))

        attempts = f["aeps_attempts_7d"]
        if attempts >= rules["high_failure_min_attempts"]:
            fail = 1 - f["aeps_success_7d"] / attempts
            prev = f["aeps_attempts_prev7"]
            prev_fail = 1 - f["aeps_success_prev7"] / prev if prev else 0
            # One bad week with few attempts can be bad luck; be sure before acting.
            sure = attempts >= rules["high_failure_sure_attempts"] or (prev >= 5 and prev_fail >= rules["high_failure_rate"])
            if fail >= rules["high_failure_rate"] and sure:
                sig.append(signal("high_failure", "high",
                                  f"{fail:.0%} of Aadhaar withdrawals failed in the last 7 days.",
                                  failure_rate=round(fail, 2), attempts=attempts))

        # Growth opportunity: a product that similar shops earn well from, but this shop doesn't offer.
        for p in PRODUCTS:
            peer = peers[shop["area_type"]][p]
            if p not in shop["products"] and peer["share"] >= rules["missing_product_min_peer_share"]:
                sig.append(signal("missing_product", "low",
                                  f"Doesn't offer {p.upper()}. Similar {shop['area_type'].replace('_', '-')} shops earn "
                                  f"{peer['share']:.0%} of their commission from it, typically {rupees(peer['typical_month_paise'])} a month.",
                                  product=p, peer_share=peer["share"], typical_month=rupees(peer["typical_month_paise"])))

    # A district-wide dip lowers the severity of this shop's own decline.
    if district in area_dips and any(s["rule"] in DECLINE_RULES for s in sig):
        context.append(f"area_dip:{district}")
        for s in sig:
            if s["rule"] in DECLINE_RULES:
                s["severity"] = "low"
                s["says"] += f" The whole of {district} is down too, so this is probably not the shop's own problem."
    return sig, context


def case_status(signals):
    rules_fired = {s["rule"] for s in signals}
    if "insufficient_data" in rules_fired:
        return "insufficient_data"
    if "data_issue" in rules_fired:
        return "data_issue"
    if any(s["severity"] in ("critical", "high", "medium") for s in signals):
        return "needs_attention"
    if rules_fired & DECLINE_RULES:
        return "area_watch"
    if "missing_product" in rules_fired:
        return "growth_opportunity"
    return "healthy"


# ---------- put it together ----------

def run_detection(conn, rules, as_of=None):
    data = load_data(conn)
    as_of = as_of or data["data_until"] + timedelta(days=1)  # the morning after the latest data
    shops = data["shops"]
    gaps = find_data_gaps(data, shops, rules, as_of)
    feats = {sid: shop_features(shop, data, as_of, gaps.get(shop["district"], frozenset()))
             for sid, shop in shops.items()}

    outages = find_data_outages(feats, shops, rules)
    outage_shops = {sid for o in outages.values() for sid in o["shops_affected"]}
    area_dips = find_area_dips(feats, shops, rules, skip_districts=set(outages))
    clusters = find_distributor_clusters(feats, shops, rules, outage_shops)
    peers = peer_product_stats(feats, shops)

    cases = []
    weight = rules["severity_weight"]
    for sid, shop in shops.items():
        f = feats[sid]
        sigs, context = shop_signals(shop, f, rules, peers, outages.get(shop["district"]), area_dips, clusters)
        usual = max(f["earn_last30"], f["earn_prev30"], f["earn_3m_ago"])
        top = max((weight[s["severity"]] for s in sigs), default=0)
        cases.append({
            "shop_id": sid,
            "district": shop["district"],
            "area_type": shop["area_type"],
            "distributor_id": shop["distributor_id"],
            "whatsapp_status": shop["whatsapp_status"],
            "status": case_status(sigs),
            "priority": top * round(usual / 100),
            "usual_monthly_commission": rupees(usual),
            "signals": sigs,
            "context": context,
            "facts": {
                "days_since_txn": f["days_since_txn"],
                "last_txn": f["last_txn"],
                "earn_last30": rupees(f["earn_last30"]),
                "earn_prev30": rupees(f["earn_prev30"]),
                "earn_3m_ago": rupees(f["earn_3m_ago"]),
                "logins_last14": f["logins_last14"],
                "logins_prev28": f["logins_prev28"],
                "tickets_30d": dict(Counter(f["tickets_30d"])),
                "plan": shop["plan"],
                "products": shop["products"],
                "earn_last7_paise": f["earn_last7"],
                "usual_week_paise": round(max(f["earn_prev28"] / 4, f["earn_prev30"] / 30 * 7, f["earn_3m_ago"] / 30 * 7)),
                "aeps_attempts_7d": f["aeps_attempts_7d"],
                "aeps_failure_7d": round(1 - f["aeps_success_7d"] / f["aeps_attempts_7d"], 2) if f["aeps_attempts_7d"] else None,
            },
        })
    cases.sort(key=lambda c: c["priority"], reverse=True)
    return {
        "as_of": as_of,
        "data_until": data["data_until"],
        "summary": dict(Counter(c["status"] for c in cases)),
        "group_findings": {"data_outages": outages, "area_dips": area_dips, "distributor_clusters": clusters,
                           "data_gaps": {d: sorted(days) for d, days in gaps.items()}},
        "peer_product_stats": peers,
        "cases": cases,
    }


def print_report(report, top_n=15):
    print(f"Morning check for {report['as_of']} (data up to {report['data_until']})")
    print("Shops by status:", report["summary"])
    g = report["group_findings"]
    for district, o in g["data_outages"].items():
        print(f"  DATA OUTAGE in {district}: {len(o['shops_affected'])} of {o['regular_shops_in_district']} "
              f"regular shops show no data for {o['no_data_for_days']} days but still use the app. Hold actions, tell the data team.")
    for district, days in g.get("data_gaps", {}).items():
        if district not in g["data_outages"]:
            print(f"  DATA GAP in {district}: no data on {len(days)} day(s), {days[0]} to {days[-1]}. "
                  f"Those days are left out of every comparison.")
    for district, a in g["area_dips"].items():
        print(f"  AREA DIP in {district}: the median shop is at {a['district_vs_before']:.0%} of its usual level "
              f"(rest of network {a['rest_of_network_vs_before']:.0%}).")
    for dist, c in g["distributor_clusters"].items():
        print(f"  DISTRIBUTOR {dist}: {len(c['stopped_shops'])} of its {c['shops_with_this_distributor']} shops stopped "
              f"between {c['stopped_between'][0]} and {c['stopped_between'][1]}.")
    print(f"\nTop {top_n} shops needing attention (priority = severity x usual monthly earnings):")
    print(f"{'shop':<6}{'district':<12}{'usual/month':>13}  main finding")
    shown = 0
    for c in report["cases"]:
        if c["status"] != "needs_attention":
            continue
        main = max(c["signals"], key=lambda s: report_weight(s["severity"]))
        extra = f" [{', '.join(c['context'])}]" if c["context"] else ""
        print(f"{c['shop_id']:<6}{c['district']:<12}{c['usual_monthly_commission']:>13}  {main['rule']}: {main['says']}{extra}")
        shown += 1
        if shown == top_n:
            break


def report_weight(severity):
    return {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}[severity]


def main():
    rules = load_json(CONFIG_DIR / "rules.json")
    conn = sqlite3.connect(DB_PATH)
    report = run_detection(conn, rules)
    conn.close()
    path = REPORTS_DIR / f"findings_{report['as_of'].isoformat()}.json"
    save_json(path, report)
    print_report(report)
    print(f"\nFull report saved to reports/{path.name}")


if __name__ == "__main__":
    main()
