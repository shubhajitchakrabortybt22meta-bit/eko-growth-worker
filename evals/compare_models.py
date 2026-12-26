"""
compare_models.py - rules vs Gemini on the same shops and the same messages.

Two tests, run once for each brain (the rules, the fast Gemini model, the stronger one):
  1. Diagnosis: day 1 of the test world. Same shops, same data for every brain.
     Scored against the hidden truth: right, honest "unknown", wrong.
  2. Reading replies: the 23 messages in evals/unseen_replies.json that no rule was
     written for. Scored on cause, money requests caught, and false money alarms.

It also counts AI calls, failures, tokens and seconds, so cost and speed sit next to quality.

    python -m evals.compare_models                  rules + fast model + stronger model
    python -m evals.compare_models --no-strong      rules + fast model only
    python -m evals.compare_models --pause 7        wait longer between AI calls (default 4 s)
    python -m evals.compare_models --rules-only     just the baseline, no key needed

Model names come from config/models.json ("model" and "stronger_model").
Writes docs/model-comparison.md (a table for the README) and reports/model_comparison.json.
"""

import argparse
import time
from datetime import datetime
from pathlib import Path

from evals.check_run import score_diagnosis
from src import simulator
from src.common import CONFIG_DIR, HIDDEN_WORLD_PATH, REPORTS_DIR, ROOT, load_json, save_json
from src.llm import LLMError, api_key, generate_json
from src.replies import ReplyReader
from src.worker import run_day

REPLIES = Path(__file__).parent / "unseen_replies.json"


def gemini_call(model, key, timeout, pause):
    """The real Gemini call, with an optional pause first so free-tier limits aren't hit.
    Shows progress every 10 calls. If the first 5 calls all fail (wrong model name, no
    quota), it stops calling this model and says why, instead of failing for 20 minutes."""
    state = {"calls": 0, "ok": 0, "failed": 0, "gave_up": False, "first_error": None}

    def call(system, user):
        if state["gave_up"]:
            raise LLMError(f"Skipped: {model} kept failing ({state['first_error']})")
        if pause:
            time.sleep(pause)
        state["calls"] += 1
        if state["calls"] % 10 == 0:
            print(f"    {state['calls']} AI calls so far ({state['failed']} failed)", flush=True)
        try:
            out = generate_json(model, system, user, key, timeout)
            state["ok"] += 1
            return out
        except LLMError as e:
            state["failed"] += 1
            state["first_error"] = state["first_error"] or str(e)[:160]
            if state["ok"] == 0 and state["failed"] >= 5:
                state["gave_up"] = True
                print(f"    {model}: the first 5 calls all failed, so the rest are skipped.\n"
                      f"    First error: {state['first_error']}", flush=True)
            raise
    call.state = state
    return call


def test_brain(kind, model=None, ai_call=None):
    # 1. Diagnosis on day 1, with fresh worker records each time.
    started = time.time()
    log = run_day(diagnoser_kind=kind, model=model, fresh=True, quiet=True, ai_call=ai_call)
    seconds = time.time() - started
    table, wrong = score_diagnosis(log, load_json(HIDDEN_WORLD_PATH))
    totals = {k: sum(row[k] for row in table.values()) for k in ("right", "honest_unknown", "wrong")}
    shops = sum(totals.values())
    d = log["ai_stats"]["diagnosis"]
    diagnosis = {"shops": shops, **totals, "wrong_cases": [list(w) for w in wrong],
                 "ai_calls": d["ai_calls"], "ai_failures": d["ai_failures"], "fell_back_to_rules": d["fallbacks"],
                 "input_tokens": d["input_tokens"], "output_tokens": d["output_tokens"], "seconds": round(seconds, 1)}

    # 2. Reading replies it has never seen.
    reader = ReplyReader(kind, model, ai_call=ai_call if kind == "gemini" else None)
    tests = load_json(REPLIES)["messages"]
    right = money_caught = false_money = fell_back = 0
    money_total = sum(1 for t in tests if t["money"])
    misses = []
    started = time.time()
    for t in tests:
        r = reader.read(t["text"])
        fell_back += r["reader"].startswith("rules (AI failed)")
        if r["cause"] == t["cause"]:
            right += 1
        else:
            misses.append([t["text"], t["cause"], r["cause"]])
        if t["money"]:
            money_caught += r["asks_for_money_or_credit"]
        elif r["asks_for_money_or_credit"]:
            false_money += 1
    replies = {"messages": len(tests), "cause_right": right, "money_requests": money_total,
               "money_caught": money_caught, "false_money_alarms": false_money, "misses": misses,
               "ai_calls": reader.stats["ai_calls"], "ai_failures": reader.stats["ai_failures"],
               "fell_back_to_rules": fell_back, "input_tokens": reader.stats["input_tokens"],
               "output_tokens": reader.stats["output_tokens"], "seconds": round(time.time() - started, 1)}
    return {"brain": "rules" if kind == "rules" else f"gemini:{model}", "diagnosis": diagnosis, "replies": replies}


def pct(a, b):
    return f"{a} of {b} ({a / b:.0%})" if b else "-"


def per_item(tokens_in, tokens_out, n):
    return f"{tokens_in / n:,.0f} in / {tokens_out / n:,.0f} out" if n and (tokens_in or tokens_out) else "-"


def cost_per_1000(r, gcfg):
    p_in, p_out = gcfg.get("usd_per_million_input_tokens"), gcfg.get("usd_per_million_output_tokens")
    d = r["diagnosis"]
    if r["brain"] == "rules":
        return "0"
    if p_in is None or p_out is None or not d["shops"]:
        return "fill prices in config/models.json"
    usd = (d["input_tokens"] * p_in + d["output_tokens"] * p_out) / 1e6 / d["shops"] * 1000
    return f"${usd:.2f}"


def markdown(results, gcfg):
    head = "| | " + " | ".join(r["brain"] for r in results) + " |"
    sep = "|---" * (len(results) + 1) + "|"
    rows = []

    def row(label, fn):
        rows.append(f"| {label} | " + " | ".join(fn(r) for r in results) + " |")

    row("**Diagnosis** (day 1, same shops)", lambda r: "")
    row("Right", lambda r: pct(r["diagnosis"]["right"], r["diagnosis"]["shops"]))
    row("Honest \"unknown\" (sent to a person)", lambda r: pct(r["diagnosis"]["honest_unknown"], r["diagnosis"]["shops"]))
    row("Wrong", lambda r: pct(r["diagnosis"]["wrong"], r["diagnosis"]["shops"]))
    row("AI failed, rules used instead", lambda r: "-" if r["brain"] == "rules" else str(r["diagnosis"]["fell_back_to_rules"]))
    row("Tokens per shop", lambda r: per_item(r["diagnosis"]["input_tokens"], r["diagnosis"]["output_tokens"], r["diagnosis"]["shops"]))
    row("Seconds per shop", lambda r: f"{r['diagnosis']['seconds'] / max(1, r['diagnosis']['shops']):.1f}")
    row("AI cost per 1,000 shops diagnosed", lambda r: cost_per_1000(r, gcfg))
    row("**Reading replies** (23 messages no rule was written for)", lambda r: "")
    row("Cause right", lambda r: pct(r["replies"]["cause_right"], r["replies"]["messages"]))
    row("Money or credit requests caught", lambda r: f"{r['replies']['money_caught']} of {r['replies']['money_requests']}")
    row("False money alarms", lambda r: str(r["replies"]["false_money_alarms"]))
    row("AI failed, rules used instead", lambda r: "-" if r["brain"] == "rules" else str(r["replies"]["fell_back_to_rules"]))
    row("Tokens per message", lambda r: per_item(r["replies"]["input_tokens"], r["replies"]["output_tokens"], r["replies"]["messages"]))
    return "\n".join([head, sep] + rows)


def main():
    ap = argparse.ArgumentParser(description="Rules vs Gemini on the same shops and messages.")
    ap.add_argument("--no-strong", action="store_true", help="skip the stronger model")
    ap.add_argument("--rules-only", action="store_true", help="only the rules (no key needed)")
    ap.add_argument("--pause", type=float, default=4.0, help="seconds to wait before each AI call (default 4)")
    args = ap.parse_args()

    gcfg = load_json(CONFIG_DIR / "models.json")["gemini"]
    brains = [("rules", None)]
    if not args.rules_only:
        brains.append(("gemini", gcfg["model"]))
        if not args.no_strong and gcfg.get("stronger_model") and gcfg["stronger_model"] != gcfg["model"]:
            brains.append(("gemini", gcfg["stronger_model"]))

    key = None
    if len(brains) > 1:
        try:
            key = api_key(gcfg["api_key_env"])
        except LLMError as e:
            raise SystemExit(f"{e}\nOr run with --rules-only.")

    simulator.main(quiet=True)  # day 1 of the test world, the same for every brain
    results = []
    for kind, model in brains:
        label = "rules" if kind == "rules" else f"gemini:{model}"
        print(f"Testing {label} ...", flush=True)
        call = gemini_call(model, key, gcfg["timeout_seconds"], args.pause) if kind == "gemini" else None
        r = test_brain(kind, model, call)
        if call is not None:
            r["ai_errors"] = {"first_error": call.state["first_error"], "gave_up": call.state["gave_up"]}
        results.append(r)
        d, rp = r["diagnosis"], r["replies"]
        print(f"  diagnosis: {d['right']} right, {d['honest_unknown']} unknown, {d['wrong']} wrong of {d['shops']}"
              f"   replies: {rp['cause_right']} of {rp['messages']} right, money {rp['money_caught']} of {rp['money_requests']}"
              + (f"   (AI failed {d['fell_back_to_rules'] + rp['fell_back_to_rules']} times)" if kind == "gemini" else ""))

    table = markdown(results, gcfg)
    stamp = datetime.now().strftime("%d %b %Y, %H:%M")
    failed = sum(r["diagnosis"]["fell_back_to_rules"] + r["replies"]["fell_back_to_rules"] for r in results)
    note = ("\n\n**Careful:** some AI calls failed and the rules were used instead, so the AI columns are partly "
            "rules. See the error lines in the run output, fix the cause (often the free-tier limit: try "
            "`--pause 4`), and run again." if failed else "")
    doc = (f"# Rules vs Gemini\n\nRun on {stamp} with `python -m evals.compare_models`. Diagnosis uses day 1 of "
           f"the made-up test world, so the rules start with an advantage there: they were written alongside it. "
           f"The replies were written separately, in mixed Hindi, Punjabi and English, and no rule was written "
           f"for them.\n\n{table}{note}\n\n")
    (ROOT / "docs").mkdir(exist_ok=True)
    path = ROOT / "docs" / "model-comparison.md"
    takeaways = "## What I take from this\n\n(To write after reading the table.)\n"
    if path.exists():  # a new run keeps what I wrote about the last one
        old = path.read_text(encoding="utf-8")
        if "## What I take from this" in old:
            takeaways = old[old.index("## What I take from this"):]
    path.write_text(doc + takeaways, encoding="utf-8")
    save_json(REPORTS_DIR / "model_comparison.json", {"run_at": stamp, "results": results})
    print("\n" + table)
    print("\nSaved docs/model-comparison.md and reports/model_comparison.json")


if __name__ == "__main__":
    main()
