"""Two human gates, both implemented with LangGraph interrupt():
   1) CSR validation  - CSR reviews the main agent's evidence and sends it up (or returns it)
   2) CSM approval    - CSM approves / overrides / rejects
Roles are enforced here, not just in the UI."""
from langgraph.types import interrupt

import portal_store
from agents import audit

CSM_OPTIONS = {"approve", "override", "reject"}


def _payload(state, stage):
    rec = state["recommendation"]
    p = {"stage": stage, "case_id": state["case_id"], "customer_id": state["customer_id"],
         "recommended_action": rec["action"], "confidence": rec["confidence"],
         "overbilled_amount": rec["overbilled_amount"], "rationale": rec["rationale"],
         "conflicts": [c["code"] for c in state["conflicts"]], "citations": rec["citations"]}
    if stage == "csm_approval":
        p["csr_validation"] = state.get("validation")
        p["options"] = sorted(CSM_OPTIONS)
    return p


def _portal(state, status, note=None, message=None):
    if state.get("dispute_id"):
        portal_store.update(state["dispute_id"], status, case_id=state["case_id"], message=message, note=note)


def request_validation(state):
    rec = state["recommendation"]
    audit.log(state["case_id"], "validation_gate", "validation_requested",
              dict(action=rec["action"], confidence=rec["confidence"], citations=rec["citations"]))
    _portal(state, "IN_REVIEW", "Our team is reviewing the evidence from our billing, meter, field and customer-care systems")
    return {}


def csr_validation(state):
    d = interrupt(_payload(state, "csr_validation"))
    if d.get("role") != "CSR":
        raise PermissionError("Only a CSR can validate a case")
    if d.get("status") not in ("validate", "return"):
        raise ValueError("decision must be 'validate' or 'return'")
    audit.log(state["case_id"], d.get("user", "CSR"), "validation_decided",
              dict(status=d["status"], comment=d.get("comment"), checklist=d.get("checklist")))
    if d["status"] == "return":
        return {"validation": d, "final_action": "manual_escalation", "approval": {"status": "not_reached"}}
    audit.log(state["case_id"], "approval_gate", "approval_requested",
              dict(action=state["recommendation"]["action"], validated_by=d.get("user")))
    _portal(state, "AWAITING_APPROVAL", "Validated by our customer-service team; awaiting final approval")
    return {"validation": d}


def route_after_csr(state):
    return "csm_approval" if state["validation"]["status"] == "validate" else "outputs"


def csm_approval(state):
    d = interrupt(_payload(state, "csm_approval"))
    if d.get("role") != "CSM":
        raise PermissionError("Only a CSM can approve a case")
    rec = state["recommendation"]
    if d.get("status") not in CSM_OPTIONS:
        raise ValueError(f"decision must be one of {sorted(CSM_OPTIONS)}")
    if d["status"] == "override" and not d.get("action"):
        raise ValueError("override requires an action")
    final = {"approve": rec["action"], "override": d.get("action"), "reject": "manual_escalation"}[d["status"]]
    audit.log(state["case_id"], d.get("user", "CSM"), "approval_decided",
              dict(status=d["status"], recommended=rec["action"], final_action=final, comment=d.get("comment")))
    return {"approval": d, "final_action": final}


def auto_clear(state):
    audit.log(state["case_id"], "approval_gate", "auto_cleared",
              dict(reason="no exception and confidence above threshold (UTILICO_APPROVE_ALL=0)"))
    return {"final_action": state["recommendation"]["action"], "approval": {"status": "not_required"},
            "validation": {"status": "not_required"}}
