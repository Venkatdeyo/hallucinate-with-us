"""Customer-facing read-only views over CC&B, MDM and OMS (the customer sees what the systems say)."""
from datetime import datetime, timedelta

import portal_store
from seed.master import BY_CUSTOMER, PERIOD_END, PERIOD_START
from tools import ccb_tools, mdm_tools, oms_tools


def supply_status(customer_id) -> dict:
    done = [w for w in oms_tools.get_work_orders(customer_id) if w["type"] == "DISCONNECT" and w["status"] == "COMPLETED"]
    recon = [w for w in oms_tools.get_work_orders(customer_id) if w["type"] == "RECONNECT" and w["status"] == "COMPLETED"]
    if done and not (recon and recon[-1]["completed_ts"] > done[-1]["completed_ts"]):
        return dict(connected=False, since=done[-1]["completed_ts"][:10], text=f"Disconnected on {done[-1]['completed_ts'][:10]}")
    return dict(connected=True, since=None, text="Connected")


def consumption(customer_id) -> dict:
    reads = mdm_tools.get_reads(customer_id, PERIOD_START, PERIOD_END)
    days = [dict(date=r["read_ts"][:10], kwh=r["kwh"], type=r["read_type"]) for r in reads]
    est = [d for d in days if d["type"] == "ESTIMATED"]
    act = [d for d in days if d["type"] == "ACTUAL"]
    return dict(period=[PERIOD_START, PERIOD_END], days=days,
                total_kwh=sum(d["kwh"] for d in days), actual_kwh=sum(d["kwh"] for d in act),
                estimated_kwh=sum(d["kwh"] for d in est), estimated_days=len(est), actual_days=len(act),
                avg_per_day=round(sum(d["kwh"] for d in days) / max(len(days), 1), 1),
                disconnect_date=supply_status(customer_id)["since"],
                last_actual_read=act[-1]["date"] if act else None)


def bill(customer_id) -> dict:
    acct = ccb_tools.get_account(customer_id)[0]
    b = ccb_tools.get_bills(customer_id)[0]
    cons = consumption(customer_id)
    gen = datetime.fromisoformat(b["generated_at"])
    open_d = [d for d in portal_store.disputes(customer_id) if d["status"] != "RESOLVED"]
    return dict(
        bill_id=b["bill_id"], account_id=acct["account_id"], meter_id=acct["meter_id"],
        name=BY_CUSTOMER[customer_id]["name"], period_start=b["period_start"], period_end=b["period_end"],
        issued=gen.date().isoformat(), due=(gen + timedelta(days=14)).date().isoformat(),
        amount=b["amount"], kwh=b["kwh"], rate=acct["rate"], bill_type=b["bill_type"],
        energy_charge=round(b["kwh"] * acct["rate"], 2),
        estimated_kwh=cons["estimated_kwh"], estimated_days=cons["estimated_days"], actual_kwh=cons["actual_kwh"],
        balance_brought_forward=acct["balance_due"], status="Under dispute" if open_d else "Issued",
        supply=supply_status(customer_id))
