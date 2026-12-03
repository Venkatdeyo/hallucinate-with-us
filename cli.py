"""python cli.py run --customer CUST-1001 [--down mdm] | pending | validate CASE | approve|override|reject CASE | trail CASE
CLI uses the built-in test users (csr.test / csm.test)."""
import argparse
import json
import sys

import auth
import workflow
from agents import audit

CSR = {k: v for k, v in auth.STAFF_USERS["csr.test"].items() if k != "pw"}
CSM = {k: v for k, v in auth.STAFF_USERS["csm.test"].items() if k != "pw"}


def run_case(customer_id, trigger="crm_dispute", graph=None, down=(), dispute_id=None):
    return workflow.start_case(customer_id, trigger, down, dispute_id, graph)


def show(case_id, res):
    if "__interrupt__" in res:
        p = res["__interrupt__"][0].value
        who = "CSR validation" if p["stage"] == "csr_validation" else "CSM approval"
        print(f"\n⏸  {case_id} PAUSED for {who}\n{json.dumps(p, indent=2)}")
        print("\nNext:\n  python cli.py validate CASE_ID\n  python cli.py approve|override|reject CASE_ID")
    else:
        print(f"\n✅ {case_id} complete — final action: {res['final_action']}")
        for k, v in res["outputs"].items():
            print(f"\n=== {k} ===\n{v}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--customer", required=True)
    r.add_argument("--trigger", default="crm_dispute",
                   choices=["oms_disconnect", "crm_dispute", "pre_bill", "csr_request", "customer_portal"])
    r.add_argument("--down", default="", help="comma list of systems to simulate as down, e.g. mdm,oms")
    sub.add_parser("pending")
    v = sub.add_parser("validate"); v.add_argument("case_id"); v.add_argument("--comment", default="")
    v.add_argument("--return", dest="ret", action="store_true")
    for name in ("approve", "override", "reject"):
        d = sub.add_parser(name); d.add_argument("case_id"); d.add_argument("--comment", default="")
        if name == "override":
            d.add_argument("--action", required=True, choices=["suppress", "prorate", "no_action", "flag_exception"])
    t = sub.add_parser("trail"); t.add_argument("case_id")
    cl = sub.add_parser("customer-login", help="manage customer portal logins")
    cl.add_argument("action", choices=["list", "remove", "disable", "restore", "delete"])
    cl.add_argument("account", nargs="?")
    a = ap.parse_args()

    if a.cmd == "run":
        cid, res, _ = run_case(a.customer, a.trigger, down=[x for x in a.down.split(",") if x]); show(cid, res)
    elif a.cmd == "pending":
        for c in workflow.list_cases():
            if c["status"].startswith("AWAITING"): print(c["case_id"], c["status"])
    elif a.cmd == "validate":
        show(a.case_id, workflow.csr_validate(a.case_id, CSR, not a.ret, a.comment))
    elif a.cmd in ("approve", "override", "reject"):
        show(a.case_id, workflow.csm_decide(a.case_id, CSM, a.cmd, getattr(a, "action", None), a.comment))
    elif a.cmd == "customer-login":
        import portal_store
        if a.action == "list":
            for u in portal_store.list_users(): print(u["account_id"], u["customer_id"], u["status"])
        else:
            ok = (portal_store.delete_user(a.account) if a.action == "delete" else
                  portal_store.set_user_status(a.account, {"remove": "REMOVED", "disable": "DISABLED", "restore": "ACTIVE"}[a.action]))
            print(f"{a.action} {a.account}: {'done' if ok else 'no such login'}  (open sessions end on their next request)")
    elif a.cmd == "trail":
        for e in audit.trail(a.case_id): print(e["ts"], e["actor"], e["event"], e["detail"][:160])


if __name__ == "__main__":
    sys.exit(main())
