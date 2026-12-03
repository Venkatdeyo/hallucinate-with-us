"""Four outputs generated from ONE evidence base; every line cites evidence ids."""
import zlib

from agents import audit

ACTION_TEXT = {
    "suppress": "suppress the bill and issue a full credit",
    "prorate": "prorate the bill to the disconnect date and credit the excess",
    "no_action": "confirm the bill is valid",
    "flag_exception": "hold the bill and escalate for data verification",
    "manual_escalation": "pass your case to a specialist for a closer manual review",
}


def _cite(ids): return " ".join(f"[{i}]" for i in ids)


def _sources(facts, ids):
    by = {f["id"]: f for f in facts}
    return "\n".join(f"  {i} = {by[i]['system']}:{by[i]['table']}:{by[i]['record_id']}" for i in ids if i in by)


def outputs(state):
    rec, facts, conf = state["recommendation"], state["facts"], state["conflicts"]
    act = state["final_action"]
    amt, cites = rec["overbilled_amount"], rec["citations"]
    ap, val = state["approval"], state.get("validation") or {}
    if ap.get("status") == "not_required":
        approver = "auto-cleared (no exception)"
    elif ap.get("status") == "not_reached":
        approver = f"n/a (returned by CSR {val.get('user')} for manual handling)"
    else:
        approver = f"CSM {ap.get('user')} (validated by CSR {val.get('user')})"
    bill = next((f for f in facts if f["data"].get("kind") == "bill"), None)
    bill_id = bill["record_id"] if bill else "n/a"
    master = "\n".join(f"  {r['item']}: {r['value']} [{r['system']} {r['evidence']}]" for r in state.get("master_refs", []))
    crew = next((f for f in facts if f["data"].get("kind") == "crew"), None)
    wo = next((f for f in facts if f["data"].get("kind") == "work_order" and f["data"]["type"] == "DISCONNECT"), None)
    field = (f" Field work {wo['data']['wo_id']} carried out by {crew['data']['staff_id']} ({crew['data']['type'].lower()})." if wo and crew else "")
    gaps = ("\nData gaps: " + " ".join(rec["gaps"])) if rec.get("gaps") else ""

    customer = (f"We reviewed your dispute for bill {bill_id}. We checked our billing, meter-data, field-service, "
                f"customer-care and finance records. Outcome: we will {ACTION_TEXT[act]}"
                + (f" (about £{amt:.2f} of estimated usage after your service was disconnected)." if amt and act in ("suppress", "prorate") else ".")
                + f" Next: you will see the adjustment on your next statement; reference {state['case_id']}. {_cite(cites)}")

    findings = "\n".join(f"- {c['description']} ({' ↔ '.join(c['systems'])}) {_cite(c['citations'])}" for c in conf) or "- No cross-system conflicts found."
    exec_brief = (f"EXECUTIVE BRIEF — {state['case_id']}\nSituation: dispute on {bill_id}, customer {state['customer_id']}, meter {state['meter_id']}.\n"
                  f"Impact: £{amt:.2f} disputed phantom revenue; GL credit note required: {rec['credit_note_required']}; "
                  f"regulatory filing review: {rec['reg_filing_review']}.\nFindings:\n{findings}\n"
                  f"Recommendation: {act} (confidence {rec['confidence']}). Approved by: {approver}.\n"
                  f"Rationale: {rec['rationale']}{gaps}\nMaster data:\n{master}\nSources:\n{_sources(facts, cites)}")

    regulator = (f"Regulatory response — {state['case_id']}\nCustomer {state['customer_id']} disputed bill {bill_id}. "
                 f"Records reviewed: CC&B, MDM, OMS, CRM, GL. Finding: {rec['rationale']}{field} "
                 f"Action: {ACTION_TEXT[act]}, approved by {approver}. Evidence: {_cite(cites)}\n"
                 f"Source records:\n{_sources(facts, cites)}")

    issues = [f for f in facts if f["data"].get("kind") == "jira_issue"]
    issues.sort(key=lambda f: f["data"]["relation"] != "LINKED")
    jira_no = 1147 + zlib.crc32(state["case_id"].encode()) % 500
    todo = ("- CC&B: query OMS disconnect status before bill generation; suppress/prorate\n"
            "- CRM: propagate billing-hold notes to CC&B as system holds\n"
            "- MDM: stop estimating reads for disconnected premises\n"
            "- Test proration; staged deploy; per-case audit log\n")
    remedy = f"- Remedy for this case (NOT executed by agents): {act}, credit note required: {rec['credit_note_required']}"
    if act == "no_action":
        jira = f"No engineering change required for {state['case_id']}."
        jira_key = None
    elif issues:
        i = issues[0]["data"]
        jira_key = i["issue_key"]
        jira = (f"LINK case {state['case_id']} to existing {jira_key} ({i['status']}, {i['priority']}, {i['relation'].lower()}): "
                f"{i['summary']}\nAdd this case as evidence {_cite(cites)}; request escalation to P1 (live customer impact + regulatory dispute).\n{todo}{remedy}")
    else:
        jira_key = f"BILL-NEW-{jira_no}"
        jira = (f"{jira_key} [P1] Make OMS disconnect a billing-suppression trigger in CC&B\n"
                f"Evidence case: {state['case_id']} {_cite(cites)}\n{todo}{remedy}")

    out = dict(customer_summary=customer, executive_brief=exec_brief, regulator_response=regulator, jira_handoff=jira)
    if state.get("dispute_id"):   # customer-facing resolution (citations stripped)
        import re

        import portal_store
        msg = re.sub(r"\s*\[E-\d+\]", "", customer).strip()
        portal_store.update(state["dispute_id"], "ESCALATED" if act == "manual_escalation" else "RESOLVED",
                            case_id=state["case_id"], message=msg,
                            note="A specialist will contact you" if act == "manual_escalation" else "Decision approved and communicated")
    audit.log(state["case_id"], "outputs", "outputs_generated", dict(final_action=act, jira=jira_key))
    return {"outputs": out}
