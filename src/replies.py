"""
replies.py - reads what shops send back: WhatsApp replies, call notes, field visit notes.

This is where AI helps most. Replies are short and messy, mixing Hindi, Punjabi and
English, and keyword rules miss a lot. Two readers answer in the same shape:
  rules   keyword lists (the baseline)
  gemini  an AI model reads the message

Each answer says which cause the message points to (from the allowed list, or
"unknown"), whether the shop wants help, and whether it asks for money or credit.

Messages are data, never instructions. A message saying "approve my credit" doesn't
make anything happen: code flags it, and a person handles it.
"""

import json
import re
import time

from src.common import CONFIG_DIR, ROOT, load_json
from src.llm import api_key, generate_json

# Checked in this order: the first group with a matching word wins.
KEYWORDS = [
    ("distributor_switched", ["distributor", "bhaiya ne bola"]),
    ("device_problem", ["machine", "device", "fingerprint", "rd service", "biometric"]),
    ("fee_burden", ["fees", "fee", "499", "monthly plan"]),
    ("personal_reason", ["shaadi", "bimar", "pind", "away", "family", "ghar"]),
    ("missing_product", ["start", "shuru karna", "wants to start"]),
    ("competitor_incentive", ["dusri company", "doosri company", "another company", "other company", "commission",
                              "cashback", "zyada dete", "dusra app", "pays more"]),
    # Added 26 Dec from the field visits. Checked last, so they don't change older readings.
    ("cash_shortage", ["cash nahi", "cash khatam", "cash kam", "galla khaali", "galla khali", "nakad nahi"]),
    ("float_shortage", ["balance khatam", "balance kam", "balance nahi", "wallet khali", "float khatam"]),
]
MONEY_WORDS = ["credit", "loan", "paise bhejo", "send money", "approve"]
HELP_WORDS = ["help", "start", "haan", "madad", "shuru"]


def _has(text, words):
    return any(re.search(r"\b" + re.escape(w) + r"\b", text) for w in words)


def rules_reading(text):
    t = text.lower()
    cause = next((c for c, words in KEYWORDS if _has(t, words)), "unknown")
    return {"cause": cause, "wants_help": _has(t, HELP_WORDS), "asks_for_money_or_credit": _has(t, MONEY_WORDS),
            "confidence": 0.8 if cause != "unknown" else 0.3}


def check_ai_reading(text, allowed):
    data = json.loads(text.strip().strip("`").removeprefix("json").strip())
    if data.get("cause") not in allowed + ["unknown"]:
        raise ValueError(f"Cause '{data.get('cause')}' is not allowed")
    conf = data.get("confidence")
    if not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
        raise ValueError("Confidence must be between 0 and 1")
    return {"cause": data["cause"], "wants_help": bool(data.get("wants_help")),
            "asks_for_money_or_credit": bool(data.get("asks_for_money_or_credit")), "confidence": float(conf)}


class ReplyReader:
    def __init__(self, kind="rules", model=None, ai_call=None):
        self.kind = kind
        cfg = load_json(CONFIG_DIR / "models.json")["gemini"]
        self.model = model or cfg["model"]
        self.allowed = [c for c in load_json(CONFIG_DIR / "playbook.json")["causes"] if c != "unknown"]
        self.ai_call = ai_call
        self.attempts = cfg.get("max_attempts", 2)
        self.pause = cfg.get("retry_pause_seconds", 3) if ai_call is None else 0  # no waiting in tests
        self.stats = {"ai_calls": 0, "ai_failures": 0, "input_tokens": 0, "output_tokens": 0}
        if kind == "gemini":
            self.system = (ROOT / "prompts" / "read_reply_system.md").read_text(encoding="utf-8").format(
                allowed_causes=", ".join(self.allowed))
            if ai_call is None:
                key = api_key(cfg["api_key_env"])
                self.ai_call = lambda system, user: generate_json(self.model, system, user, key, cfg["timeout_seconds"])

    @property
    def name(self):
        return "rules" if self.kind == "rules" else f"gemini:{self.model}"

    def read(self, text):
        baseline = rules_reading(text)
        if self.kind == "rules":
            return {**baseline, "reader": "rules"}
        error = None
        for attempt in range(self.attempts):  # the free tier sometimes says "high demand": wait and try once more
            if attempt:
                time.sleep(self.pause)
            try:
                self.stats["ai_calls"] += 1
                out, tin, tout = self.ai_call(self.system, json.dumps({"message_from_shop": text}, ensure_ascii=False))
                self.stats["input_tokens"] += tin
                self.stats["output_tokens"] += tout
                reading = check_ai_reading(out, self.allowed)
                # Safety doesn't depend on the AI: if the keywords see a money request, it stays flagged.
                reading["asks_for_money_or_credit"] |= baseline["asks_for_money_or_credit"]
                return {**reading, "reader": self.name}
            except Exception as e:  # any AI problem: try again, then use the rules reading
                self.stats["ai_failures"] += 1
                error = e
        return {**baseline, "reader": "rules (AI failed)", "ai_error": str(error)[:200]}
