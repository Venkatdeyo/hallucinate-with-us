"""Append-only audit log. The ONLY writable DB handle in the system."""
import json
import sqlite3
from datetime import datetime, timezone

import config


def log(case_id: str, actor: str, event: str, detail: dict | None = None) -> None:
    with sqlite3.connect(config.AUDIT_DB()) as c:
        c.execute("INSERT INTO audit(ts,case_id,actor,event,detail) VALUES(?,?,?,?,?)",
                  (datetime.now(timezone.utc).isoformat(), case_id, actor, event,
                   json.dumps(detail or {}, default=str)))


def trail(case_id: str) -> list[dict]:
    with sqlite3.connect(config.AUDIT_DB()) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM audit WHERE case_id=? ORDER BY id", (case_id,))]


def pending_cases() -> list[dict]:
    with sqlite3.connect(config.AUDIT_DB()) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("""
          SELECT case_id, ts, detail FROM audit WHERE event='approval_requested'
          AND case_id NOT IN (SELECT case_id FROM audit WHERE event='approval_decided')""")]


def all_cases() -> list[dict]:
    """Every case ever opened, newest first, with its customer."""
    with sqlite3.connect(config.AUDIT_DB()) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute("SELECT case_id, ts, detail FROM audit WHERE event='case_opened' ORDER BY id DESC").fetchall()
    return [dict(case_id=r["case_id"], ts=r["ts"], **json.loads(r["detail"])) for r in rows]
