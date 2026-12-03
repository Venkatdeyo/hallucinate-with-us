import pytest
from langgraph.checkpoint.memory import MemorySaver

import workflow
from agents import audit
from cli import CSM, CSR, run_case
from graph import build_graph
from seed.scenarios import SCENARIOS


def full_flow(cust, g, csm=None):
    case, res, _ = run_case(cust, graph=g)
    assert res["__interrupt__"][0].value["stage"] == "csr_validation" and "outputs" not in res
    res = workflow.csr_validate(case, CSR, comment="ok", graph=g)
    assert res["__interrupt__"][0].value["stage"] == "csm_approval" and "outputs" not in res
    res = workflow.csm_decide(case, CSM, **(csm or dict(status="approve")), graph=g)
    return case, res


@pytest.mark.parametrize("sc", SCENARIOS, ids=lambda s: f"{s['n']:02d}-{s['cust']}")
def test_scenario(sc):
    g = build_graph(MemorySaver())
    case, res = full_flow(sc["cust"], g)       # conflict AND valid cases both need CSR -> CSM
    exp = sc["expect"]
    rec = res["recommendation"]
    assert rec["action"] == exp["action"] and res["final_action"] == exp["action"]
    assert rec["reg_filing_review"] == exp["reg_filing"]
    ids = {f["id"] for f in res["facts"]}
    assert set(rec["citations"]) <= ids and rec["citations"]
    for c in res["conflicts"]:
        assert c["citations"] and set(c["citations"]) <= ids
    assert set(res["outputs"]) == {"customer_summary", "executive_brief", "regulator_response", "jira_handoff"}
    assert "validated by CSR" in res["outputs"]["executive_brief"]
    events = [e["event"] for e in audit.trail(case)]
    for e in ("case_opened", "recommendation", "validation_decided", "approval_decided", "outputs_generated"):
        assert e in events


def test_override_reject_and_csr_return():
    g = build_graph(MemorySaver())
    _, res = full_flow("CUST-1001", g, dict(status="override", action="suppress", comment="goodwill"))
    assert res["final_action"] == "suppress" and res["recommendation"]["action"] == "prorate"
    _, res = full_flow("CUST-1005", g, dict(status="reject"))
    assert res["final_action"] == "manual_escalation"
    case, _, _ = run_case("CUST-1004", graph=g)         # CSR returns it: CSM is never asked
    res = workflow.csr_validate(case, CSR, validate=False, comment="needs field visit", graph=g)
    assert "__interrupt__" not in res and res["final_action"] == "manual_escalation"
    assert "approval_requested" not in [e["event"] for e in audit.trail(case)]


def test_roles_enforced():
    g = build_graph(MemorySaver())
    case, _, _ = run_case("CUST-1001", graph=g)
    with pytest.raises(PermissionError):
        workflow.csm_decide(case, CSM, "approve", graph=g)      # CSM cannot skip the CSR step
    with pytest.raises(PermissionError):
        workflow.csr_validate(case, CSM, graph=g)
    workflow.csr_validate(case, CSR, graph=g)
    with pytest.raises(PermissionError):
        workflow.csm_decide(case, CSR, "approve", graph=g)      # CSR cannot approve
    assert workflow.csm_decide(case, CSM, "approve", graph=g)["final_action"] == "prorate"
