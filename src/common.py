"""Shared helpers: file paths, reading and writing JSON, showing money."""

import json
import sys
from datetime import date
from pathlib import Path

# Windows: print Hindi/Hinglish text and symbols safely, even when output is saved to a file.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
REPORTS_DIR = ROOT / "reports"

DB_PATH = DATA_DIR / "eko_sim.db"                  # what the worker is allowed to see
HIDDEN_WORLD_PATH = DATA_DIR / "hidden_world.json"  # the hidden truth, for scoring only

PRODUCTS = ["aeps", "dmt", "bbps", "recharge"]


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, default=_to_text)


def _to_text(value):
    """Lets json.dump write dates."""
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"Can't save {type(value)} to JSON")


def rupees(paise):
    """Money is stored as whole paise. Show it as rupees, e.g. 123456 -> 'Rs 1,235'."""
    return f"Rs {paise / 100:,.0f}"
