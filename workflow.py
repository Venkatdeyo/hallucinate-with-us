"""Case lifecycle used by the staff dashboard, portal and CLI. Role checks live here AND in the graph."""
import functools

from langgraph.types import Command

from agents import audit
from agents.orchestrator import new_case_id
from graph import build_graph, default_checkpointer


@functools.lru_cache(maxsize=1)
def get_graph():
    return build_graph(default_checkpointer())


def _cfg(case_id): return {"configurable": {"thread_id": case_id}}


def start_case(customer_id, trigger="crm_dispute", down=(), dispute_id=None, graph=None):
    graph = graph or get_graph()
    case_id = new_case_id(customer_id)
    state = {"case_id": case_id, "customer_id": customer_id, "trigger": trigger, "simulate_outage": list(down)}
    if dispute_id:
        state["dispute_id"] = dispute_id
        import portal_store
        portal_store.update(dispute_id, "IN_REVIEW", case_id=case_id, note="Case opened; main agent gathering evidence")
    return case_id, graph.invoke(state, _cfg(case_id)), graph


def load(case_id, graph=None):
    """-> (state values, pending interrupt payload or None). payload['stage'] says which human is up."""
    snap = (graph or get_graph()).get_state(_cfg(case_id))
    payload = next((i.value for t in snap.tasks for i in t.interrupts), None)
    return snap.values, payload


def status_of(values, payload) -> str:
    if payload:
        return "AWAITING_CSR" if payload["stage"] == "csr_validation" else "AWAITING_CSM"
    if values.get("outputs"):
        return "RETURNED" if values.get("final_action") == "manual_escalation" else "COMPLETE"
    return "RUNNING"


def _require_stage(case_id, stage, graph):
    # never resume the graph at the wrong gate: a rejected resume would leave a stale decision behind
    _, payload = load(case_id, graph)
    if not payload or payload["stage"] != stage:
        raise PermissionError(f"Case is not awaiting {stage.replace('_', ' ')}")


def csr_validate(case_id, user, validate=True, comment="", checklist=None, graph=None):
    if user.get("role") != "CSR":
        raise PermissionError("Only a CSR can validate a case")
    _require_stage(case_id, "csr_validation", graph)
    dec = dict(status="validate" if validate else "return", role="CSR", user=user["name"], comment=comment, checklist=checklist)
    return (graph or get_graph()).invoke(Command(resume=dec), _cfg(case_id))


def csm_decide(case_id, user, status, action=None, comment="", graph=None):
    if user.get("role") != "CSM":
        raise PermissionError("Only a CSM can approve a case")
    _require_stage(case_id, "csm_approval", graph)
    dec = dict(status=status, role="CSM", user=user["name"], comment=comment)
    if action:
        dec["action"] = action
    return (graph or get_graph()).invoke(Command(resume=dec), _cfg(case_id))


def list_cases(graph=None, limit=60):
    rows = []
    for c in audit.all_cases()[:limit]:
        try:
            v, p = load(c["case_id"], graph)
        except Exception:
            continue
        if not v.get("recommendation"):
            continue
        rec = v["recommendation"]
        import portal_store
        comment = (portal_store.get(c["dispute_id"]) or {}).get("description") if c.get("dispute_id") else None
        rows.append(dict(comment=comment, case_id=c["case_id"], customer_id=c["customer_id"], trigger=c.get("trigger"),
                         dispute_id=c.get("dispute_id"), ts=c["ts"], status=status_of(v, p),
                         action=v.get("final_action") or rec["action"], confidence=rec["confidence"],
                         amount=rec["overbilled_amount"]))
    return rows
