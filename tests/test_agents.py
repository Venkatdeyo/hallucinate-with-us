"""Main agent + SQL skills: conditional drill-down, text signals, status reporting,
outage / crash isolation, and a complete master-data capture."""
import pytest
from langgraph.checkpoint.memory import MemorySaver

from agents.interpret import interpret
import workflow
from cli import CSM, CSR, run_case
from graph import build_graph


def run(cust, down=()):
    g = build_graph(MemorySaver())
    case, res, g = run_case(cust, graph=g, down=down)
    return case, res, g


def steps(res, system):
    return [s["tool"] for r in res["agent_reports"] if r["system"] == system for s in r["steps"]]


def sigs(res):
    return {f["data"]["signal"] for f in res["facts"] if f["data"].get("kind") == "finding"}


def test_free_text_hold_detected_though_flag_is_zero():
    _, res, _ = run("CUST-1009")
    note = next(f for f in res["facts"] if f["data"].get("kind") == "note")
    assert note["data"]["billing_hold"] == 0          # structured data says NO hold
    assert "HOLD_REQUESTED" in sigs(res)               # agent read the text
    assert any(c["code"] == "HOLD_NOT_PROPAGATED" for c in res["conflicts"])
    assert res["recommendation"]["reg_filing_review"] is True


def test_negation_not_misread():
    assert interpret("customer did not ask to hold billing", "crm") == []
    assert [s["signal"] for s in interpret("Please hold my bill", "crm")] == ["HOLD_REQUESTED"]


def test_llm_style_quote_must_exist_in_text():
    from agents import interpret as mod
    assert all(s["quote"] in "I moved out on 15 November" for s in mod._rules("I moved out on 15 November", "crm"))


def test_adaptive_drilldown_only_when_needed():
    _, valid, _ = run("CUST-1010")                      # no estimates -> no estimation drill-down
    assert "get_estimation_log" not in steps(valid, "MDM")
    _, classic, _ = run("CUST-1001")
    assert "get_estimation_log" in steps(classic, "MDM")
    assert "ESTIMATOR_ASSUMED_ACTIVE" in sigs(classic) and "NO_OMS_LOOKUP" in sigs(classic)
    _, swap, _ = run("CUST-1008")                       # meter mismatch -> asset history lookup
    assert "get_asset_history" in steps(swap, "OMS") and "METER_RETIRED" in sigs(swap)
    assert "get_asset_history" not in steps(classic, "OMS")


def test_jira_links_existing_issue_instead_of_new():
    case, res, g = run("CUST-1001")
    workflow.csr_validate(case, CSR, graph=g)
    res = workflow.csm_decide(case, CSM, "approve", graph=g)
    assert "BILL-1098" in res["outputs"]["jira_handoff"] and "BILL-NEW" not in res["outputs"]["jira_handoff"]


def test_findings_trace_to_source_facts():
    _, res, _ = run("CUST-1001")
    ids = {f["id"] for f in res["facts"]}
    for f in res["facts"]:
        if f["data"].get("kind") == "finding":
            assert f["derived_from"] and set(f["derived_from"]) <= ids


@pytest.mark.parametrize("down", ["mdm", "oms", "ccb"])
def test_required_system_outage_blocks_confident_answer(down):
    case, res, g = run("CUST-1001", down=[down])
    assert "__interrupt__" in res                       # always needs the DRI
    rec = res["recommendation"]
    assert rec["action"] == "flag_exception" and rec["confidence"] <= 0.4
    assert any(c["code"] == "SOURCE_UNAVAILABLE" for c in res["conflicts"])
    assert next(r for r in res["agent_reports"] if r["system"].lower().startswith(down[:2]))["status"] == "UNAVAILABLE"


def test_optional_system_outage_degrades_confidence():
    _, res, _ = run("CUST-1002", down=["crm"])          # normally auto-cleared no_action
    assert res["recommendation"]["confidence"] <= 0.7 and "__interrupt__" in res
    assert "CRM" in " ".join(res["recommendation"]["gaps"])


def test_master_data_complete_for_classic_case():
    case, res, g = run("CUST-1001")
    items = {r["item"] for r in res["master_refs"]}
    for need in ["Customer #", "Meter # (CC&B)", "Meter # (MDM)", "Meter # (OMS)" if False else "Work order # / meter (OMS)",
                 "Disconnection request #", "Employee/Contractor ID (field)", "Dispute ticket #", "GL credit note #",
                 "Jira ticket #", "GL posting #", "Bill #"]:
        assert need in items, need
    vals = {r["item"]: r["value"] for r in res["master_refs"]}
    assert vals["GL credit note #"].startswith("CN-1001") and "BILL-1098" in vals["Jira ticket #"]
    assert "EMPLOYEE" in vals["Employee/Contractor ID (field)"]
    _, res3, _ = run("CUST-1004")                        # contractor-assigned
    assert any("CONTRACTOR" in r["value"] for r in res3["master_refs"] if r["item"].startswith("Employee/Contractor"))


def test_one_main_agent_calls_six_sql_skills():
    from agents import skills
    g = build_graph(MemorySaver())
    agent_nodes = set(g.get_graph().nodes) - {"__start__", "__end__"}
    assert "main_agent" in agent_nodes and not any(n.endswith("_agent") and n != "main_agent" for n in agent_nodes)
    assert set(skills.SKILLS) == {"ccb", "mdm", "oms", "crm", "gl", "jira"}
    _, res, _ = run("CUST-1001")
    assert len(res["agent_reports"]) == 6 and all(r["skill"].endswith("_skill") for r in res["agent_reports"])


def test_crashing_skill_is_isolated(monkeypatch):
    from agents import skills

    def boom(state): raise RuntimeError("db exploded")
    monkeypatch.setitem(skills.SKILLS["gl"], "fn", boom)
    _, res, _ = run("CUST-1001")
    gl = next(r for r in res["agent_reports"] if r["system"] == "GL")
    assert gl["status"] == "UNAVAILABLE" and "db exploded" in gl["gaps"][0]
    assert res["recommendation"]["confidence"] <= 0.7 and "__interrupt__" in res   # case continues, degraded
