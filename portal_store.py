"""Customer-portal store: disputes, callbacks, status timeline. This is the portal's own
writable DB; it never touches the 6 business systems (agents read it, read-only, via CRM)."""
import json
import sqlite3
from datetime import datetime, timezone

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS dispute(dispute_id TEXT PRIMARY KEY, customer_id TEXT, channel TEXT, category TEXT,
  description TEXT, status TEXT, case_id TEXT, customer_message TEXT, created_ts TEXT, updated_ts TEXT);
CREATE TABLE IF NOT EXISTS dispute_event(id INTEGER PRIMARY KEY AUTOINCREMENT, dispute_id TEXT, ts TEXT, status TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS portal_user(account_id TEXT PRIMARY KEY, customer_id TEXT UNIQUE, pw_hash TEXT,
  status TEXT, updated_ts TEXT);
CREATE TABLE IF NOT EXISTS callback(callback_id TEXT PRIMARY KEY, customer_id TEXT, dispute_id TEXT, phone TEXT,
  preferred_time TEXT, created_ts TEXT);
"""
STATUS_LABEL = {"SUBMITTED": "Received", "IN_REVIEW": "Under review", "AWAITING_APPROVAL": "Awaiting final approval",
                "RESOLVED": "Resolved", "ESCALATED": "With a specialist"}


def _now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _c():
    c = sqlite3.connect(config.PORTAL_DB(), timeout=10)
    c.row_factory = sqlite3.Row
    fresh_users = not c.execute("SELECT 1 FROM sqlite_master WHERE name='portal_user'").fetchone()
    c.executescript(SCHEMA)
    if fresh_users:                      # first run / older DB: link every known customer to a login once
        seed_users(c)
    if "transcript" not in [r[1] for r in c.execute("PRAGMA table_info(dispute)")]:
        c.execute("ALTER TABLE dispute ADD COLUMN transcript TEXT")   # chat comments captured with the ticket
    return c


def init(): _c().close()


def create_dispute(customer_id, channel, category, description, transcript=None) -> dict:
    with _c() as c:
        n = c.execute("SELECT COUNT(*) FROM dispute").fetchone()[0] + 1
        did = f"DSP-{n:04d}"
        c.execute("INSERT INTO dispute(dispute_id,customer_id,channel,category,description,status,case_id,customer_message,created_ts,updated_ts,transcript) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (did, customer_id, channel, category, description, "SUBMITTED", None, None, _now(), _now(),
                   json.dumps(transcript) if transcript else None))
        c.execute("INSERT INTO dispute_event(dispute_id,ts,status,note) VALUES(?,?,?,?)",
                  (did, _now(), "SUBMITTED", f"Received via {channel}"))
    return get(did)


def get(dispute_id) -> dict | None:
    with _c() as c:
        r = c.execute("SELECT * FROM dispute WHERE dispute_id=?", (dispute_id,)).fetchone()
    return dict(r) if r else None


def disputes(customer_id=None, unstarted=False) -> list[dict]:
    q, p = "SELECT * FROM dispute", []
    cond = []
    if customer_id: cond.append("customer_id=?"); p.append(customer_id)
    if unstarted: cond.append("case_id IS NULL")
    if cond: q += " WHERE " + " AND ".join(cond)
    with _c() as c:
        return [dict(r) for r in c.execute(q + " ORDER BY created_ts DESC", p)]


def events(dispute_id) -> list[dict]:
    with _c() as c:
        return [dict(r) for r in c.execute("SELECT ts,status,note FROM dispute_event WHERE dispute_id=? ORDER BY id", (dispute_id,))]


def update(dispute_id, status, case_id=None, message=None, note=None):
    with _c() as c:
        c.execute("UPDATE dispute SET status=?, case_id=COALESCE(?,case_id), customer_message=COALESCE(?,customer_message), updated_ts=? WHERE dispute_id=?",
                  (status, case_id, message, _now(), dispute_id))
        c.execute("INSERT INTO dispute_event(dispute_id,ts,status,note) VALUES(?,?,?,?)",
                  (dispute_id, _now(), status, note or STATUS_LABEL.get(status, status)))


def create_callback(customer_id, dispute_id, phone, preferred_time) -> str:
    with _c() as c:
        n = c.execute("SELECT COUNT(*) FROM callback").fetchone()[0] + 1
        cb = f"CB-{n:04d}"
        c.execute("INSERT INTO callback VALUES(?,?,?,?,?,?)", (cb, customer_id, dispute_id, phone, preferred_time, _now()))
    return cb


def transcript(dispute: dict | None) -> list[dict]:
    """[{role: customer|bot, text, ts}] as saved with the ticket."""
    try:
        return json.loads((dispute or {}).get("transcript") or "[]")
    except ValueError:
        return []


# ---------------------------------------------------------------- customer login registry
def seed_users(conn=None):
    """One ACTIVE login per customer in master data (demo seed). Removing/disabling a row blocks that login."""
    import auth
    from seed.master import CUSTOMERS
    own = conn is None
    c = conn or _c()
    c.executemany("INSERT OR IGNORE INTO portal_user VALUES(?,?,?,?,?)",
                  [(x["account_id"], x["customer_id"], auth.CUSTOMER_PW, "ACTIVE", _now()) for x in CUSTOMERS])
    c.commit()
    if own:
        c.close()


def get_user(login) -> dict | None:
    key = (login or "").strip().upper()
    with _c() as c:
        r = c.execute("SELECT * FROM portal_user WHERE upper(account_id)=? OR upper(customer_id)=?", (key, key)).fetchone()
    return dict(r) if r else None


def user_for_customer(customer_id) -> dict | None:
    with _c() as c:
        r = c.execute("SELECT * FROM portal_user WHERE customer_id=?", (customer_id,)).fetchone()
    return dict(r) if r else None


def set_user_status(account_id, status) -> bool:
    """status: ACTIVE | DISABLED | REMOVED (soft: tickets are kept for the audit trail)."""
    with _c() as c:
        n = c.execute("UPDATE portal_user SET status=?, updated_ts=? WHERE account_id=?", (status, _now(), account_id.upper())).rowcount
    return bool(n)


def delete_user(account_id) -> bool:
    with _c() as c:
        return bool(c.execute("DELETE FROM portal_user WHERE account_id=?", (account_id.upper(),)).rowcount)


def list_users() -> list[dict]:
    with _c() as c:
        return [dict(r) for r in c.execute("SELECT account_id, customer_id, status, updated_ts FROM portal_user ORDER BY account_id")]
