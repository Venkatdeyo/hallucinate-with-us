from tools.db import select


def get_tickets(customer_id): return select("crm", "SELECT * FROM ticket WHERE customer_id=? ORDER BY opened_ts", (customer_id,))
def get_notes(customer_id): return select("crm", "SELECT * FROM note WHERE customer_id=?", (customer_id,))


def get_portal_disputes(customer_id):
    """Customer-portal intake channel (read-only view of portal.db). Open disputes only."""
    import sqlite3

    import config
    p = config.PORTAL_DB()
    if not p.exists():
        return []
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM dispute WHERE customer_id=? AND status!='RESOLVED' ORDER BY created_ts", (customer_id,))]
    except sqlite3.Error:
        return []
    finally:
        conn.close()
