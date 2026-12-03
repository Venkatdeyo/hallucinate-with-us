import operator
from typing import Annotated, Any, TypedDict


class CaseState(TypedDict, total=False):
    case_id: str
    trigger: str                      # oms_disconnect | crm_dispute | pre_bill | csr_request
    customer_id: str
    dispute_id: str                   # customer-portal dispute that opened this case (optional)
    simulate_outage: list[str]        # system ids (ccb|mdm|oms|crm|gl|jira) to treat as down
    meter_id: str                     # resolved from CC&B by the orchestrator
    started_at: float
    raw_evidence: Annotated[list[dict], operator.add]   # facts gathered by the skills
    agent_reports: Annotated[list[dict], operator.add]  # status / queries / gaps per skill
    facts: list[dict]                 # evidence store: deduped, ids assigned
    master_refs: list[dict]
    conflicts: list[dict]
    recommendation: dict[str, Any]
    validation: dict[str, Any]        # stage 1 human: CSR validation
    approval: dict[str, Any]          # stage 2 human: CSM approval
    final_action: str
    outputs: dict[str, str]
