import pytest
from fastapi.testclient import TestClient

import portal_store
import workflow
from cli import CSM, CSR
from portal.server import app


@pytest.fixture()
def client():
    c = TestClient(app)
    assert c.post("/api/login", json=dict(login="ACC-2001", password="nope")).status_code == 401
    assert c.get("/api/bill").status_code == 401                    # nothing without login
    assert c.post("/api/login", json=dict(login="ACC-2001", password="Utilico@123")).status_code == 200
    return c


def test_bill_and_consumption(client):
    b = client.get("/api/bill").json()
    assert b["bill_id"] == "BILL-CUST-1001-202611" and b["supply"]["connected"] is False and b["estimated_days"] == 15
    u = client.get("/api/consumption").json()
    assert len(u["days"]) == 30 and u["estimated_days"] == 15


def test_customer_only_sees_own_data():
    c = TestClient(app)
    c.post("/api/login", json=dict(login="ACC-2010", password="Utilico@123"))
    assert c.get("/api/bill").json()["supply"]["connected"] is True
    assert c.get("/api/disputes").json() == []


def test_chatbot_grounded_and_raises_ticket(client):
    r = client.post("/api/chat", json=dict(message="I was disconnected")).json()
    assert "15 days" in " ".join(r["messages"]) and "Raise a dispute" in r["chips"]
    client.post("/api/chat", json=dict(message="Raise a dispute"))
    client.post("/api/chat", json=dict(message="Billed after disconnection"))
    client.post("/api/chat", json=dict(message="I moved out on 15 November and power was cut"))
    r = client.post("/api/chat", json=dict(message="Submit dispute")).json()
    assert r["dispute"]["dispute_id"].startswith("DSP-") and r["dispute"]["channel"] == "chatbot"


def test_ticket_to_resolution_end_to_end(client):
    d = client.post("/api/disputes", json=dict(category="Billed after disconnection",
                                              description="I moved out on 15 November and the power was cut.",
                                              channel="web_form")).json()
    got = next(x for x in client.get("/api/disputes").json() if x["dispute_id"] == d["dispute_id"])
    assert got["status"] == "IN_REVIEW" and got["case_id"]         # agents ran automatically
    assert got["customer_message"] is None                          # no outcome before approval
    # the customer's own words reached the CRM agent
    vals, payload = workflow.load(got["case_id"])
    assert payload["stage"] == "csr_validation"
    assert any(f["data"].get("kind") == "portal_dispute" for f in vals["facts"])
    workflow.csr_validate(got["case_id"], CSR)
    assert portal_store.get(d["dispute_id"])["status"] == "AWAITING_APPROVAL"
    assert portal_store.get(d["dispute_id"])["customer_message"] is None
    workflow.csm_decide(got["case_id"], CSM, "approve")
    final = next(x for x in client.get("/api/disputes").json() if x["dispute_id"] == d["dispute_id"])
    assert final["status"] == "RESOLVED" and "prorate" in final["customer_message"] and "[E-" not in final["customer_message"]
    assert [e["status"] for e in final["events"]][0] == "SUBMITTED" and final["events"][-1]["status"] == "RESOLVED"


def test_callback_creates_ticket_and_case(client):
    r = client.post("/api/callback", json=dict(phone="07700900123", preferred_time="Morning (8–12)")).json()
    assert r["callback_id"].startswith("CB-") and r["dispute"]["channel"] == "callback"


def test_chat_comments_saved_with_ticket_and_read_by_agent(client):
    for m in ["hello", "I was disconnected", "Raise a dispute", "Billed after disconnection",
              "I moved out on 15 November and the power was cut."]:
        client.post("/api/chat", json=dict(message=m))
    d = client.post("/api/chat", json=dict(message="Submit dispute")).json()["dispute"]
    saved = portal_store.get(d["dispute_id"])
    tr = portal_store.transcript(saved)
    said = [m["text"] for m in tr if m["role"] == "customer"]
    assert "I was disconnected" in said and "I moved out on 15 November and the power was cut." in said
    assert any(m["role"] == "bot" for m in tr)
    assert tr[0]["text"] != "hi"                                     # auto-greeting is not logged as a customer comment
    # the agent read it, and the dashboard list carries the comment
    case = next(x for x in client.get("/api/disputes").json() if x["dispute_id"] == d["dispute_id"])["case_id"]
    vals, _ = workflow.load(case)
    assert any(f["data"].get("signal") == "CLAIMS_DISCONNECT" and f["data"].get("source_table") == "portal" for f in vals["facts"])
    row = next(r for r in workflow.list_cases() if r["dispute_id"] == d["dispute_id"])
    assert "moved out on 15 November" in row["comment"]
    # next chat ticket starts with a fresh conversation
    client.post("/api/chat", json=dict(message="Raise a dispute"))
    client.post("/api/chat", json=dict(message="Something else"))
    client.post("/api/chat", json=dict(message="second ticket text"))
    d2 = client.post("/api/chat", json=dict(message="Submit dispute")).json()["dispute"]
    said2 = [m["text"] for m in portal_store.transcript(portal_store.get(d2["dispute_id"])) if m["role"] == "customer"]
    assert "I moved out on 15 November and the power was cut." not in said2 and "second ticket text" in said2


# ---------------------------------------------------------------- login lifecycle
def _login(acc, pw="Utilico@123"):
    c = TestClient(app)
    return c, c.post("/api/login", json=dict(login=acc, password=pw))


def test_removed_customer_login_stops_working_immediately():
    c, r = _login("ACC-2003")
    assert r.status_code == 200 and c.get("/api/bill").status_code == 200
    try:
        portal_store.set_user_status("ACC-2003", "REMOVED")
        r1 = c.get("/api/bill")                                            # open session dies on the very next request
        assert r1.status_code == 401 and "no longer active" in r1.json()["detail"]
        assert c.get("/api/me").status_code == 401
        assert c.post("/api/chat", json=dict(message="hi")).status_code == 401
        assert c.post("/api/disputes", json=dict(category="x", description="not allowed now")).status_code == 401
        assert _login("ACC-2003")[1].status_code == 401                    # and no new login
        assert _login("CUST-1003")[1].status_code == 401                   # by customer id either
    finally:
        portal_store.set_user_status("ACC-2003", "ACTIVE")
    assert _login("ACC-2003")[1].status_code == 200                        # restoring brings it back


def test_disabled_and_deleted_link_block_login():
    for action in ("disable", "delete"):
        c, r = _login("ACC-2004")
        assert r.status_code == 200
        try:
            if action == "disable":
                portal_store.set_user_status("ACC-2004", "DISABLED")
            else:
                portal_store.delete_user("ACC-2004")
            assert c.get("/api/bill").status_code == 401
            assert _login("ACC-2004")[1].status_code == 401
        finally:
            portal_store.delete_user("ACC-2004")
            portal_store.seed_users()                                       # restore the demo link
    assert _login("ACC-2004")[1].status_code == 200


def test_login_blocked_when_account_removed_from_ccb():
    import sqlite3

    import config
    path = config.db_path("ccb")
    with sqlite3.connect(path) as db:
        row = db.execute("SELECT * FROM account WHERE customer_id='CUST-1005'").fetchone()
    c, r = _login("ACC-2005")
    assert r.status_code == 200
    try:
        with sqlite3.connect(path) as db:
            db.execute("DELETE FROM account WHERE customer_id='CUST-1005'")
        assert c.get("/api/bill").status_code == 401                        # CC&B is the system of record
        assert _login("ACC-2005")[1].status_code == 401
    finally:
        with sqlite3.connect(path) as db:
            db.execute("INSERT INTO account VALUES(?,?,?,?,?,?,?)", row)
    assert _login("ACC-2005")[1].status_code == 200


def test_other_customers_unaffected_by_a_removal():
    other, r = _login("ACC-2006")
    assert r.status_code == 200
    portal_store.set_user_status("ACC-2007", "REMOVED")
    try:
        assert other.get("/api/bill").status_code == 200
    finally:
        portal_store.set_user_status("ACC-2007", "ACTIVE")
