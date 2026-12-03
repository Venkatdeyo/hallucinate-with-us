import time
import uuid

from agents import audit
from agents.masterdata import master_refs
from tools import ccb_tools


def new_case_id(customer_id: str) -> str:
    return f"CASE-{customer_id}-{uuid.uuid4().hex[:6]}"


def orchestrator(state):
    """Opens the case, resolves the meter via CC&B (falls back gracefully if CC&B is down)."""
    cid = state["customer_id"]
    down = state.get("simulate_outage") or []
    acct = [] if "ccb" in down else ccb_tools.get_account(cid)
    if not acct and "ccb" not in down:
        audit.log(state["case_id"], "main_agent", "case_rejected", dict(reason="unknown customer"))
        raise ValueError(f"unknown customer {cid}")
    plan = ["ccb", "mdm", "oms", "crm", "gl", "jira"]
    meter = acct[0]["meter_id"] if acct else None
    audit.log(state["case_id"], "main_agent", "case_opened",
              dict(trigger=state["trigger"], dispute_id=state.get("dispute_id"), customer_id=cid, meter_id=meter, plan=plan, simulate_outage=down))
    return {"meter_id": meter, "started_at": time.time()}


def evidence_store(state):
    """Fan-in: dedupe, assign stable ids E-001.., resolve finding -> source-fact links."""
    order = {"CC&B": 0, "MDM": 1, "OMS": 2, "CRM": 3, "GL": 4, "JIRA": 5}
    seen, facts = set(), []
    for f in sorted(state["raw_evidence"], key=lambda f: (order[f["system"]], f["table"], f["record_id"])):
        key = (f["system"], f["table"], f["record_id"], f["claim"])
        if key in seen:
            continue
        seen.add(key)
        facts.append({**f, "id": f"E-{len(facts) + 1:03d}"})
    by_key = {f["key"]: f["id"] for f in facts}
    for f in facts:   # findings are derived from facts: keep the lineage
        if f["data"].get("kind") == "finding":
            f["derived_from"] = [by_key[r] for r in f["data"]["refs"] if r in by_key]
    refs = master_refs(facts)
    audit.log(state["case_id"], "main_agent", "evidence_stored",
              dict(count=len(facts), findings=sum(1 for f in facts if f["table"] == "finding"),
                   sources=[f"{f['id']}={f['system']}:{f['table']}:{f['record_id']}" for f in facts]))
    return {"facts": facts, "master_refs": refs}
