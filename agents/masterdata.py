"""Cross-system master-data keys for a case (case-study appendix), each tied to its source."""


def master_refs(facts: list[dict]) -> list[dict]:
    rows = []
    k = lambda kind: [f for f in facts if f["data"].get("kind") == kind]   # noqa: E731

    def add(item, value, system, f=None):
        rows.append(dict(item=item, value=value, system=system, evidence=f["id"] if f else ""))

    for a in k("account")[:1]:
        add("Customer #", a["data"]["customer_id"], "CC&B", a)
        add("Account #", a["data"]["account_id"], "CC&B", a)
        add("Meter # (CC&B)", a["data"]["meter_id"], "CC&B", a)
    for b in k("bill")[:1]:
        add("Bill #", b["data"]["bill_id"], "CC&B", b)
    for m in k("meter"):
        add("Meter # (MDM)", f"{m['data']['meter_id']} ({m['data']['status']})", "MDM", m)
    for r in k("disconnect_request"):
        add("Disconnection request #", r["data"]["request_id"], "OMS", r)
    for w in k("work_order"):
        add("Work order # / meter (OMS)", f"{w['data']['wo_id']} / {w['data']['meter_id']}", "OMS", w)
    for p in k("crew"):
        add("Employee/Contractor ID (field)", f"{p['data']['staff_id']} ({p['data']['type']}, {p['data']['org']})", "OMS", p)
    for t in k("ticket"):
        add("Dispute ticket #" if t["data"]["type"] == "BILLING_DISPUTE" else "Prior complaint ticket #",
            t["data"]["ticket_id"], "CRM", t)
    for d in k("portal_dispute"):
        add("Customer portal dispute #", f"{d['data']['dispute_id']} ({d['data']['channel']})", "CRM", d)
    for n in k("note"):
        add("Employee ID (CRM note author)", n["data"]["author_id"], "CRM", n)
    for p in k("posting"):
        add("GL posting #", f"{p['data']['posting_id']} ({p['data']['status']})", "GL", p)
    cn = k("credit_note")
    for n in cn:
        add("GL credit note #", f"{n['data']['credit_note_id']} ({n['data']['status']})", "GL", n)
    if not cn:
        add("GL credit note #", "none yet (Finance raises on approval)", "GL")
    js = k("jira_issue")
    for j in js:
        add("Jira ticket #", f"{j['data']['issue_key']} ({j['data']['relation'].lower()})", "JIRA", j)
    if not js:
        add("Jira ticket #", "none (new ticket if needed)", "JIRA")
    return rows
