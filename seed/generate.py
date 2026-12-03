"""Build the 6 independent SQLite DBs (+ audit.db) from master + scenarios.
Run:  python -m seed.generate"""
import sqlite3

import config
from seed.master import (BILL_GENERATED, CUSTOMERS, DISPUTE_OPENED, JIRA_ISSUES,
                         PERIOD_END, PERIOD_START, STAFF)
from seed.scenarios import SCENARIOS

SCHEMAS = {
    "ccb": """
      CREATE TABLE account(account_id TEXT PRIMARY KEY, customer_id TEXT, meter_id TEXT,
        premise_status TEXT, status TEXT, rate REAL, balance_due REAL);
      CREATE TABLE bill(bill_id TEXT PRIMARY KEY, account_id TEXT, customer_id TEXT, meter_id TEXT,
        period_start TEXT, period_end TEXT, tz TEXT, kwh REAL, amount REAL, bill_type TEXT,
        generated_at TEXT, rules_executed TEXT);
      CREATE TABLE bill_calc_log(bill_id TEXT, step_no INTEGER, step TEXT, result TEXT);""",
    "mdm": """
      CREATE TABLE meter(meter_id TEXT PRIMARY KEY, customer_id TEXT, status TEXT);
      CREATE TABLE read(read_id TEXT PRIMARY KEY, meter_id TEXT, customer_id TEXT, read_ts TEXT,
        kwh REAL, read_type TEXT, estimation_reason TEXT);
      CREATE TABLE estimation_log(est_id TEXT PRIMARY KEY, customer_id TEXT, meter_id TEXT,
        from_ts TEXT, to_ts TEXT, algorithm TEXT, premise_status_assumed TEXT, reason TEXT);""",
    "oms": """
      CREATE TABLE disconnection_request(request_id TEXT PRIMARY KEY, customer_id TEXT, meter_id TEXT,
        requested_ts TEXT, requested_by TEXT, channel TEXT, reason TEXT, status TEXT);
      CREATE TABLE work_order(wo_id TEXT PRIMARY KEY, request_id TEXT, customer_id TEXT, meter_id TEXT,
        type TEXT, status TEXT, scheduled_ts TEXT, completed_ts TEXT, tz TEXT, reason TEXT,
        assigned_to TEXT, tech_notes TEXT);
      CREATE TABLE crew(staff_id TEXT PRIMARY KEY, name TEXT, type TEXT, org TEXT);
      CREATE TABLE asset_history(meter_id TEXT, customer_id TEXT, status TEXT, installed_ts TEXT,
        removed_ts TEXT, replaced_by TEXT, note TEXT);""",
    "crm": """
      CREATE TABLE ticket(ticket_id TEXT PRIMARY KEY, customer_id TEXT, type TEXT, opened_ts TEXT,
        status TEXT, narrative TEXT, owner_id TEXT, jira_ref TEXT);
      CREATE TABLE note(note_id TEXT PRIMARY KEY, ticket_id TEXT, customer_id TEXT, author_id TEXT,
        text TEXT, system_action INTEGER, billing_hold INTEGER);""",
    "gl": """
      CREATE TABLE posting(posting_id TEXT PRIMARY KEY, customer_id TEXT, bill_id TEXT, amount REAL,
        posted_ts TEXT, status TEXT);
      CREATE TABLE credit_note(credit_note_id TEXT PRIMARY KEY, customer_id TEXT, bill_id TEXT,
        amount REAL, status TEXT, created_by TEXT, created_ts TEXT);
      CREATE TABLE reg_filing_flag(customer_id TEXT, bill_id TEXT, required INTEGER);""",
    "jira": """
      CREATE TABLE issue(issue_key TEXT PRIMARY KEY, summary TEXT, status TEXT, priority TEXT,
        component TEXT, created TEXT);
      CREATE TABLE issue_link(issue_key TEXT, customer_id TEXT, relation TEXT);""",
}

AUDIT_SCHEMA = """
  CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, case_id TEXT,
    actor TEXT, event TEXT, detail TEXT);
  CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
    BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;
  CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
    BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;"""


def _day(d: int, time: str = "00:00:00") -> str:
    return f"2026-11-{d:02d}T{time}+00:00"


def build() -> None:
    cdir = config.data_dir()
    for f in cdir.glob("*.db*"):
        f.unlink()
    conns = {s: sqlite3.connect(config.db_path(s)) for s in config.SYSTEMS}
    for s, ddl in SCHEMAS.items():
        conns[s].executescript(ddl)
    cust = {c["customer_id"]: c for c in CUSTOMERS}

    conns["oms"].executemany("INSERT INTO crew VALUES(?,?,?,?)",
                             [(s["staff_id"], s["name"], s["type"], s["org"]) for s in STAFF])
    conns["jira"].executemany("INSERT INTO issue VALUES(?,?,?,?,?,?)",
                              [(i["issue_key"], i["summary"], i["status"], i["priority"], i["component"], i["created"])
                               for i in JIRA_ISSUES])

    for sc in SCENARIOS:
        c = cust[sc["cust"]]
        cid, mid, aid = c["customer_id"], c["meter_id"], c["account_id"]
        n = cid.split("-")[1]
        dc = sc["disconnect"]
        dday = dc["day"] if dc else None
        completed = bool(dc) and dc.get("status", "COMPLETED") == "COMPLETED"
        rate, kd = sc["rate"], sc["kwh_day"]
        reconn = sc.get("reconnect_day")

        # ---- MDM
        conns["mdm"].execute("INSERT INTO meter VALUES(?,?,?)", (mid, cid, "INSTALLED"))
        if sc.get("legacy_meter"):
            conns["mdm"].execute("INSERT INTO meter VALUES(?,?,?)", (sc["legacy_meter"], cid, "REMOVED"))
            conns["oms"].execute("INSERT INTO asset_history VALUES(?,?,?,?,?,?,?)", (
                sc["legacy_meter"], cid, "REMOVED", "2019-03-02", "2026-09-14", mid,
                "Meter exchange; legacy id retained on open orders"))
            conns["oms"].execute("INSERT INTO asset_history VALUES(?,?,?,?,?,?,?)", (
                mid, cid, "INSTALLED", "2026-09-14", None, None, "Replacement meter"))
        est_from = {"estimated_after": (dday if dc else 31), "actual_to_disconnect": 99, "actual_full": 99}[sc["reads"]]
        last_day = dday if sc["reads"] == "actual_to_disconnect" else 30
        total_kwh = post_kwh = 0.0
        for d in range(1, last_day + 1):
            gap = reconn and dday < d <= reconn
            is_est = d > est_from
            kwh = 0.0 if gap else float(kd)
            total_kwh += kwh
            post_kwh += kwh if is_est else 0
            conns["mdm"].execute("INSERT INTO read VALUES(?,?,?,?,?,?,?)", (
                f"READ-{n}-{d:03d}", mid, cid, _day(d), kwh,
                "ESTIMATED" if is_est else "ACTUAL", "NO_ACTUAL_READ_DEFAULT_ESTIMATE" if is_est else None))
        if sc["reads"] == "estimated_after":
            conns["mdm"].execute("INSERT INTO estimation_log VALUES(?,?,?,?,?,?,?,?)", (
                f"EST-{n}", cid, mid, _day(est_from + 1), _day(30), "PRIOR_PERIOD_AVERAGE", "ACTIVE",
                "NO_ACTUAL_READ_RECEIVED"))

        # ---- OMS
        if dc:
            wo_mid = dc.get("meter_id", mid)
            t = dc.get("time", "10:00:00")
            req_day = max(1, dday - 3) if dc["reason"] != "NON_PAYMENT" else max(1, dday - 6)
            conns["oms"].execute("INSERT INTO disconnection_request VALUES(?,?,?,?,?,?,?,?)", (
                f"DR-{n}", cid, wo_mid, _day(req_day, "09:00:00"), sc["requested_by"],
                "SYSTEM" if dc["reason"] == "NON_PAYMENT" else "PHONE", dc["reason"],
                "FULFILLED" if completed else "OPEN"))
            conns["oms"].execute("INSERT INTO work_order VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
                f"WO-{n}-D", f"DR-{n}", cid, wo_mid, "DISCONNECT", "COMPLETED" if completed else "SCHEDULED",
                _day(dday, t), _day(dday, t) if completed else None, "UTC", dc["reason"],
                sc["assigned"], sc["tech_notes"]))
        if reconn:
            conns["oms"].execute("INSERT INTO work_order VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
                f"WO-{n}-R", None, cid, mid, "RECONNECT", "COMPLETED", _day(reconn, "09:00:00"),
                _day(reconn, "09:00:00"), "UTC", "RESTORED", sc["assigned"], "Reconnected, supply restored."))

        # ---- CC&B (billing ran blindly: no OMS / CRM lookup)
        conns["ccb"].execute("INSERT INTO account VALUES(?,?,?,?,?,?,?)",
                             (aid, cid, mid, "ACTIVE", "ACTIVE", rate, sc.get("balance_due", 0.0)))
        bill_id = f"BILL-{cid}-202611"
        conns["ccb"].execute("INSERT INTO bill VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
            bill_id, aid, cid, mid, PERIOD_START, PERIOD_END, sc.get("ccb_tz", "UTC"),
            total_kwh, round(total_kwh * rate, 2), sc["bill_type"], BILL_GENERATED,
            "RATE_APPLY,TAX,LATE_FEE,FULL_CYCLE_CALC"))
        steps = [("PREMISE_STATUS_CHECK", "ACTIVE (CC&B own record)"), ("USAGE_FROM_MDM", f"{total_kwh:.0f} kWh"),
                 ("RATE_APPLY", f"{rate}/kWh"), ("OMS_LOOKUP", "NOT_PERFORMED"), ("CRM_HOLD_CHECK", "NOT_PERFORMED"),
                 ("TAX", "OK")]
        conns["ccb"].executemany("INSERT INTO bill_calc_log VALUES(?,?,?,?)",
                                 [(bill_id, i + 1, s, r) for i, (s, r) in enumerate(steps)])

        # ---- CRM
        conns["crm"].execute("INSERT INTO ticket VALUES(?,?,?,?,?,?,?,?)", (
            f"TKT-{n}-D", cid, "BILLING_DISPUTE", DISPUTE_OPENED, "OPEN", sc["claim"], "EMP-103",
            (sc["jira"] or [None])[0]))
        if sc["prior_complaint"]:
            conns["crm"].execute("INSERT INTO ticket VALUES(?,?,?,?,?,?,?,?)", (
                f"TKT-{n}-P", cid, "BILLING_COMPLAINT", "2026-10-12T14:00:00+00:00", "CLOSED",
                "Earlier complaint about estimated reads.", "EMP-104", None))
        for i, nt in enumerate(sc["crm_notes"], 1):
            conns["crm"].execute("INSERT INTO note VALUES(?,?,?,?,?,?,?)", (
                f"NOTE-{n}-{i}", f"TKT-{n}-P" if sc["prior_complaint"] else f"TKT-{n}-D", cid,
                nt["author"], nt["text"], int(nt["action"]), int(nt["hold"])))

        # ---- GL
        if sc["gl"]:
            conns["gl"].execute("INSERT INTO posting VALUES(?,?,?,?,?,?)", (
                f"GLP-{n}", cid, bill_id, round(total_kwh * rate, 2), "2026-12-01T06:00:00+00:00", sc["gl"]))
        if sc["credit_note"]:
            amt = round(post_kwh * rate, 2) if sc["credit_note"] == "DRAFT" else round(15 * kd * rate, 2)
            conns["gl"].execute("INSERT INTO credit_note VALUES(?,?,?,?,?,?,?)", (
                f"CN-{n}", cid, bill_id, amt, sc["credit_note"], "EMP-102", "2026-12-04T10:00:00+00:00"))

        # ---- Jira
        for key in sc["jira"]:
            conns["jira"].execute("INSERT INTO issue_link VALUES(?,?,?)", (key, cid, "LINKED"))

    for conn in conns.values():
        conn.commit()
        conn.close()
    with sqlite3.connect(config.AUDIT_DB()) as a:
        a.executescript(AUDIT_SCHEMA)
    import portal_store
    portal_store.init()


if __name__ == "__main__":
    build()
    print(f"Generated {len(config.SYSTEMS)} system DBs + audit.db in {config.data_dir()}")
