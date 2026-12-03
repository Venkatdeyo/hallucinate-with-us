"""Read-only access layer. Agents can ONLY reach business data through this."""
import sqlite3

import config


def open_readonly(system: str) -> sqlite3.Connection:
    # Layer 1: OS-level read-only open. Layer 2: PRAGMA query_only.
    conn = sqlite3.connect(f"file:{config.db_path(system)}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row
    return conn


def select(system: str, sql: str, params: tuple = ()) -> list[dict]:
    # Layer 3: callers are fixed, parameterised SELECTs defined in *_tools.py.
    assert sql.lstrip().upper().startswith("SELECT"), "read-only tools run SELECT only"
    with open_readonly(system) as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
