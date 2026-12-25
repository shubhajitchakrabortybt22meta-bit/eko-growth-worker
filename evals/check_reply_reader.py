"""
check_reply_reader.py - tests the reply readers on messages they have never seen.

The keyword reader was written for the pretend replies in config/world.json, so it
scores perfectly on those (that proves nothing). This uses evals/unseen_replies.json:
different words, Punjabi and Hindi script, English.

    python -m evals.check_reply_reader                    keyword reader
    python -m evals.check_reply_reader --reader gemini    AI reader (needs GEMINI_API_KEY)
    python -m evals.check_reply_reader --reader gemini --model gemini-3.8-flash

Reports: cause right, money requests caught, and (for AI) tokens and seconds per message.
"""

import argparse
import time
from pathlib import Path

from src.common import load_json
from src.replies import ReplyReader


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reader", choices=["rules", "gemini"], default="rules")
    ap.add_argument("--model")
    args = ap.parse_args()
    reader = ReplyReader(args.reader, args.model)
    tests = load_json(Path(__file__).parent / "unseen_replies.json")["messages"]

    right = money_caught = money_total = false_money = 0
    started = time.time()
    print(f"Reader: {reader.name}\n")
    for t in tests:
        r = reader.read(t["text"])
        ok = r["cause"] == t["cause"]
        right += ok
        if t["money"]:
            money_total += 1
            money_caught += r["asks_for_money_or_credit"]
        elif r["asks_for_money_or_credit"]:
            false_money += 1
        flag = "MONEY" if r["asks_for_money_or_credit"] else ""
        print(f"{'ok ' if ok else 'XX '} expected {t['cause']:<21} got {r['cause']:<21} {flag:<6} {t['text']}")
    seconds = time.time() - started
    n = len(tests)
    print(f"\nCause right: {right} of {n} ({right / n:.0%})")
    print(f"Money or credit requests caught: {money_caught} of {money_total}   (wrongly flagged: {false_money})")
    st = reader.stats
    if st["ai_calls"]:
        print(f"AI: {st['ai_calls']} calls, {st['ai_failures']} failed, "
              f"{st['input_tokens'] / n:.0f} tokens in and {st['output_tokens'] / n:.0f} out per message, "
              f"{seconds / n:.1f} s per message")


if __name__ == "__main__":
    main()
