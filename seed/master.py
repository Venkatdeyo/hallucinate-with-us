"""Single source of truth for shared identifiers. Every system DB is generated
from this module, which is what keeps customer_id / meter_id / staff ids in sync."""

PERIOD_START = "2026-11-01"
PERIOD_END = "2026-11-30"
BILL_GENERATED = "2026-12-01T02:00:00+00:00"
DISPUTE_OPENED = "2026-12-03T09:15:00+00:00"

NAMES = ["Asha Rao", "Brian Cole", "Carla Mendes", "Dev Patel", "Elena Petrova",
         "Farid Khan", "Grace Liu", "Hector Silva", "Ingrid Olsen", "James Okafor",
         "Jordan Blake", "Kiran Desai", "Lena Fischer", "Mateo Ruiz", "Nora Quinn"]

CUSTOMERS = [
    dict(customer_id=f"CUST-{1001 + i}", account_id=f"ACC-{2001 + i}",
         meter_id=f"MTR-{5001 + i}", premise_id=f"PRM-{3001 + i}", name=NAMES[i])
    for i in range(len(NAMES))
]
BY_CUSTOMER = {c["customer_id"]: c for c in CUSTOMERS}

# Employee / contractor master data (appendix: "Employee/Contractor ID")
STAFF = [
    dict(staff_id="EMP-101", name="R. Alvarez", type="EMPLOYEE", org="Utilico Field Ops"),
    dict(staff_id="EMP-102", name="M. Chen", type="EMPLOYEE", org="Utilico Credit & Collections"),
    dict(staff_id="EMP-103", name="S. Iyer", type="EMPLOYEE", org="Utilico Customer Care (CSR)"),
    dict(staff_id="EMP-104", name="T. Brooks", type="EMPLOYEE", org="Utilico Customer Care (CSR)"),
    dict(staff_id="CON-201", name="K. Dube", type="CONTRACTOR", org="GridServe Contractors"),
    dict(staff_id="CON-202", name="L. Novak", type="CONTRACTOR", org="GridServe Contractors"),
]

# Engineering backlog (appendix: "Jira ticket#")
JIRA_ISSUES = [
    dict(issue_key="BILL-1098", summary="OMS disconnect does not suppress CC&B billing; estimated reads continue",
         status="OPEN", priority="P2", component="CC&B-OMS-Integration", created="2026-10-20"),
    dict(issue_key="BILL-1102", summary="MDM estimation fallback ignores disconnected premises",
         status="IN_PROGRESS", priority="P2", component="MDM", created="2026-11-02"),
    dict(issue_key="BILL-0877", summary="Late fee rounding on prorated bills",
         status="CLOSED", priority="P3", component="CC&B-Rating", created="2026-05-11"),
]
