import sqlite3

import pytest

import config
from seed.master import CUSTOMERS, STAFF
from seed.scenarios import SCENARIOS
from tools.db import open_readonly

LEGACY = {s["legacy_meter"] for s in SCENARIOS if s.get("legacy_meter")}


def _col(system, sql):
    with open_readonly(system) as c:
        return {tuple(r) for r in c.execute(sql)}


def test_fifteen_customers_each_with_a_scenario():
    assert len(CUSTOMERS) == 15 and {c["customer_id"] for c in CUSTOMERS} == {s["cust"] for s in SCENARIOS}


def test_customers_in_every_customer_keyed_system():
    want = {c["customer_id"] for c in CUSTOMERS}
    for sys_, tbl in [("ccb", "account"), ("mdm", "meter"), ("crm", "ticket"), ("gl", "posting")]:
        assert {r[0] for r in _col(sys_, f"SELECT DISTINCT customer_id FROM {tbl}")} == want, sys_
    assert want - {r[0] for r in _col("oms", "SELECT DISTINCT customer_id FROM work_order")} == {"CUST-1010", "CUST-1012"}   # no disconnect


def test_customer_meter_pairs_in_sync():
    master = {(c["customer_id"], c["meter_id"]) for c in CUSTOMERS}
    assert _col("ccb", "SELECT customer_id, meter_id FROM account") == master
    assert {p for p in _col("mdm", "SELECT customer_id, meter_id FROM meter") if p[1] not in LEGACY} == master
    assert {p for p in _col("oms", "SELECT customer_id, meter_id FROM work_order") if p[1] not in LEGACY} <= master


def test_staff_ids_resolve_everywhere():
    ids = {s["staff_id"] for s in STAFF}
    assert {r[0] for r in _col("oms", "SELECT assigned_to FROM work_order WHERE assigned_to IS NOT NULL")} <= ids
    assert {r[0] for r in _col("oms", "SELECT requested_by FROM disconnection_request")} <= ids
    assert {r[0] for r in _col("crm", "SELECT author_id FROM note")} <= ids
    assert {r[0] for r in _col("crm", "SELECT owner_id FROM ticket")} <= ids
    assert {r[0] for r in _col("gl", "SELECT created_by FROM credit_note")} <= ids


def test_cross_system_references_resolve():
    reqs = {r[0] for r in _col("oms", "SELECT request_id FROM disconnection_request")}
    assert {r[0] for r in _col("oms", "SELECT request_id FROM work_order WHERE request_id IS NOT NULL")} <= reqs
    keys = {r[0] for r in _col("jira", "SELECT issue_key FROM issue")}
    assert {r[0] for r in _col("jira", "SELECT issue_key FROM issue_link")} <= keys
    assert {r[0] for r in _col("crm", "SELECT jira_ref FROM ticket WHERE jira_ref IS NOT NULL")} <= keys
    bills = {r[0] for r in _col("ccb", "SELECT bill_id FROM bill")}
    assert {r[0] for r in _col("gl", "SELECT bill_id FROM posting")} <= bills
    assert {r[0] for r in _col("gl", "SELECT bill_id FROM credit_note")} <= bills


@pytest.mark.parametrize("system", config.SYSTEMS)
def test_business_dbs_reject_writes(system):
    with open_readonly(system) as c:
        table = c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone()[0]
        with pytest.raises(sqlite3.OperationalError):
            c.execute(f"DELETE FROM {table}")


def test_audit_is_append_only():
    with sqlite3.connect(config.AUDIT_DB()) as c:
        c.execute("INSERT INTO audit(ts,case_id,actor,event,detail) VALUES('t','c','a','e','{}')")
        with pytest.raises(sqlite3.DatabaseError):
            c.execute("UPDATE audit SET event='x'")
        with pytest.raises(sqlite3.DatabaseError):
            c.execute("DELETE FROM audit")


def test_all_test_logins_work_only_in_their_own_view():
    import auth
    for role, other in (("CSR", "CSM"), ("CSM", "CSR")):
        assert len(auth.TEST_CREDENTIALS[role]) >= 3
        for u, pw, name in auth.TEST_CREDENTIALS[role]:
            assert auth.verify_staff(u, pw, role)["name"] == name
            assert auth.verify_staff(u, pw, other) is None           # role-bound
            assert auth.verify_staff(u, pw + "x", role) is None
    assert len({u for r in ("CSR", "CSM") for u, _, _ in auth.TEST_CREDENTIALS[r]}) == 7
    for acc, pw, _ in auth.TEST_CREDENTIALS["Customer"]:
        assert auth.verify_customer(acc, pw)
