"""
store.py - the worker's own records, kept in data/worker.db.

This is separate from data/eko_sim.db (Eko's platform data). It holds what the
worker thought and did:
  diagnoses      what it thought was wrong with each shop, and how sure it was
  interventions  every action taken, when to check back, and the outcome
  reply_readings what each shop message was read to mean
  learning       for each cause and action: how often it was tried, how often it worked
  approvals      actions waiting for a person to approve or reject
  outbox         WhatsApp messages sent (one row per message, never twice)
  tasks          work handed to people: support calls, field visits, alerts
  audit_log      every decision, written BEFORE acting, chained with hashes so
                 nobody can quietly change history
"""

import hashlib
import json
import sqlite3

from src.common import DATA_DIR

WORKER_DB = DATA_DIR / "worker.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_date TEXT, idem_key TEXT, target TEXT,
    action_id TEXT, status TEXT, detail TEXT, prev_hash TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS diagnoses (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_date TEXT, shop_id TEXT, diagnoser TEXT,
    top_cause TEXT, confidence REAL, body TEXT);
CREATE TABLE IF NOT EXISTS interventions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, idem_key TEXT UNIQUE, run_date TEXT, target TEXT,
    action_id TEXT, channel TEXT, cause TEXT, confidence REAL, follow_up_on TEXT,
    outcome TEXT DEFAULT 'pending', outcome_on TEXT, notes TEXT,
    signal TEXT, baseline_week INTEGER, product TEXT);
CREATE TABLE IF NOT EXISTS reply_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, shop_id TEXT, channel TEXT, text TEXT,
    reader TEXT, cause TEXT, wants_help INTEGER, asks_money INTEGER, confidence REAL,
    UNIQUE (date, shop_id, text));
CREATE TABLE IF NOT EXISTS learning (
    cause TEXT, action_id TEXT, tries INTEGER DEFAULT 0, successes INTEGER DEFAULT 0,
    PRIMARY KEY (cause, action_id));
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, idem_key TEXT UNIQUE, run_date TEXT, target TEXT,
    action_id TEXT, cause TEXT, confidence REAL, reason TEXT, status TEXT DEFAULT 'pending',
    decided_by TEXT, decided_on TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT, idem_key TEXT UNIQUE, run_date TEXT, shop_id TEXT,
    template TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, idem_key TEXT UNIQUE, run_date TEXT, team TEXT,
    target TEXT, action_id TEXT, details TEXT, status TEXT DEFAULT 'open');
"""

GENESIS = "0" * 64  # the "previous hash" of the very first audit entry


def connect(path=WORKER_DB, fresh=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    if fresh and path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _entry_hash(prev_hash, row):
    text = prev_hash + json.dumps(row, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def audit(conn, run_date, idem_key, target, action_id, status, detail):
    """Append one line to the audit log and save it to disk straight away."""
    last = conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev = last["hash"] if last else GENESIS
    row = {"run_date": run_date, "idem_key": idem_key, "target": target,
           "action_id": action_id, "status": status, "detail": json.dumps(detail, ensure_ascii=False)}
    conn.execute(
        "INSERT INTO audit_log (run_date, idem_key, target, action_id, status, detail, prev_hash, hash) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (run_date, idem_key, target, action_id, status, row["detail"], prev, _entry_hash(prev, row)))
    conn.commit()


def verify_audit_chain(conn):
    """Recompute every hash. If anyone edited or deleted a line, the chain breaks there."""
    prev = GENESIS
    rows = conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
    for r in rows:
        row = {k: r[k] for k in ("run_date", "idem_key", "target", "action_id", "status", "detail")}
        if r["prev_hash"] != prev or r["hash"] != _entry_hash(prev, row):
            return False, len(rows), r["id"]
        prev = r["hash"]
    return True, len(rows), None
