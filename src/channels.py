"""
channels.py - pretend WhatsApp, call and visit systems.

Nothing here reaches a real person. WhatsApp messages go to the `outbox` table and
calls, visits and alerts become `tasks` for a team.

The fake WhatsApp sometimes times out, like a real provider. Half of those
timeouts happen AFTER the message went out (the reply got lost). That's the
dangerous case: a careless retry would send the message twice. Every message
carries an idempotency key, and the outbox refuses a second message with the
same key, so a retry can never double-send.
"""

class ChannelTimeout(Exception):
    """The provider didn't answer in time. Safe to retry with the same key."""


def render(template, values):
    """Fill a pre-approved template. Only numbers and product names go in; never free text."""
    return template["text"].format(**values)


def send_whatsapp(conn, run_date, idem_key, shop_id, template_id, templates, values, timeout_chance, rng):
    """Send one templated WhatsApp message. Returns 'sent' or 'already_sent'."""
    if conn.execute("SELECT 1 FROM outbox WHERE idem_key = ?", (idem_key,)).fetchone():
        return "already_sent"
    body = render(templates[template_id], values)
    if rng.random() < timeout_chance:
        if rng.random() < 0.5:  # it went out, but we never heard back
            conn.execute("INSERT INTO outbox (idem_key, run_date, shop_id, template, body) VALUES (?,?,?,?,?)",
                         (idem_key, run_date, shop_id, template_id, body))
            conn.commit()
        raise ChannelTimeout(f"WhatsApp provider timed out for {shop_id}")
    conn.execute("INSERT INTO outbox (idem_key, run_date, shop_id, template, body) VALUES (?,?,?,?,?)",
                 (idem_key, run_date, shop_id, template_id, body))
    conn.commit()
    return "sent"


def create_task(conn, run_date, idem_key, team, target, action_id, details):
    """Hand work to a team (support call, field visit, alert). Same key -> same task, never two."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO tasks (idem_key, run_date, team, target, action_id, details) VALUES (?,?,?,?,?,?)",
        (idem_key, run_date, team, target, action_id, details))
    conn.commit()
    return "created" if cur.rowcount else "already_created"
