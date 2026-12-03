"""Conflict & recommendation analysis (called by the main agent). Deterministic rules over cited evidence AND the
skill findings; an LLM (optional) may only rephrase the rationale."""
import os
import time as _time
from datetime import datetime, timedelta

import config
from agents import audit

REQUIRED = ("CC&B", "MDM", "OMS")      # cannot judge bill validity without these


def _ts(s): return datetime.fromisoformat(s)


def recommend(facts: list[dict], reports: list[dict] = ()) -> tuple[list[dict], dict]:
    conflicts: list[dict] = []
    kind = lambda k: [f for f in facts if f["data"].get("kind") == k]            # noqa: E731
    sig = lambda s: [f for f in kind("finding") if f["data"]["signal"] == s]     # noqa: E731

    def C(*fs):   # citations: evidence ids + the facts a finding was derived from
        out = []
        for f in fs:
            if isinstance(f, str):
                out.append(f)
            elif f:
                out += [f["id"], *f.get("derived_from", [])]
        return list(dict.fromkeys(out))

    def conflict(code, systems, desc, cites):
        if cites:  # a claim without a citation is dropped (audit-trail rule)
            conflicts.append(dict(code=code, systems=systems, description=desc, citations=cites))

    rep = {r["system"]: r for r in reports}
    degraded = [s for s, r in rep.items() if r["status"] != "OK"]
    req_down = [s for s in REQUIRED if s in degraded]
    opt_down = [s for s in degraded if s not in REQUIRED]
    gaps = [g for r in rep.values() for g in r["gaps"]]

    rec = dict(action="no_action", confidence=0.95, post_disconnect_kwh=0.0, overbilled_amount=0.0,
               reg_filing_review=False, credit_note_required=False, citations=[], reasons=[], gaps=gaps,
               hold_source=None, existing_credit_note=None)

    def finish(action, conf, reason, cites):
        if opt_down:
            conf = min(conf, 0.70)
            reason += f" Not verified: {', '.join(opt_down)} unavailable."
        rec.update(action=action, confidence=round(conf, 2))
        rec["reasons"].append(reason)
        rec["citations"] = sorted(set(rec["citations"] + cites))
        return conflicts, rec

    if req_down:
        cites = [f"REPORT:{s}" for s in req_down]
        conflict("SOURCE_UNAVAILABLE", req_down, f"{', '.join(req_down)} could not be queried; the bill cannot be verified.", cites)
        return finish("flag_exception", 0.40, f"Required source(s) {', '.join(req_down)} unavailable: do not suppress or confirm the bill until data is restored.", cites)
    if opt_down:
        conflict("SOURCE_UNAVAILABLE", opt_down, f"{', '.join(opt_down)} unavailable; findings from those systems are missing.",
                 [f"REPORT:{s}" for s in opt_down])

    acct = (kind("account") or [None])[0]
    bill = (kind("bill") or [None])[0]
    wos = kind("work_order")
    disc = [w for w in wos if w["data"]["type"] == "DISCONNECT"]
    recon = [w for w in wos if w["data"]["type"] == "RECONNECT" and w["data"]["status"] == "COMPLETED"]
    est = (kind("estimated_reads") or [None])[0]
    tickets = [t for t in kind("ticket") if t["data"]["type"] == "BILLING_COMPLAINT"]
    gl = (kind("posting") or [None])[0]
    cn = (kind("credit_note") or [None])[0]
    if cn:
        rec["existing_credit_note"] = f"{cn['data']['credit_note_id']} ({cn['data']['status']}, £{cn['data']['amount']:.2f})"

    if not (acct and bill):
        return finish("flag_exception", 0.3, "No bill/account found in CC&B for this customer.", C(acct, bill))
    base = C(acct, bill)

    # 1) identifier consistency across systems
    bad = [w for w in wos if w["data"]["meter_id"] != acct["data"]["meter_id"]]
    if bad:
        retired = sig("METER_RETIRED")
        conflict("ID_MISMATCH", ["OMS", "CC&B"],
                 f"OMS order(s) reference meter {bad[0]['data']['meter_id']} but CC&B uses {acct['data']['meter_id']}."
                 + (f" {retired[0]['claim']}" if retired else ""), C(acct, *bad, *retired))
        return finish("flag_exception", 0.40,
                      "Meter identifiers disagree across systems" +
                      (f" (order targets retired meter, replaced by {retired[0]['data']['replaced_by']})" if retired else "") +
                      "; manual data fix and field verification needed before any billing action.", C(acct, *bad, *retired))

    # 2) is there a confirmed disconnect?
    done = [w for w in disc if w["data"]["status"] == "COMPLETED"]
    if not done:
        pending = [w for w in disc if w["data"]["status"] != "COMPLETED"]
        access = sig("ACCESS_FAILED")
        if pending and est:
            conflict("DISCONNECT_UNCONFIRMED", ["OMS", "MDM"],
                     "Customer says service was cut; OMS shows the disconnect order only scheduled, while MDM keeps estimating reads."
                     + (" Technician note: access failed." if access else ""), C(*pending, est, *access))
            return finish("flag_exception", 0.55,
                          "Disconnect not confirmed complete in OMS" + (" (technician could not access the meter)" if access else "") +
                          "; field verification needed.", C(bill, *pending, est, *access))
        return finish("no_action", 0.95, "No completed disconnect on record; bill is consistent with an active premise.", C(acct, bill, *pending))
    d = done[-1]
    dts = _ts(d["data"]["completed_ts"])
    rec_cites = C(bill, d)

    # 3) reconnected before billing?
    back = [r for r in recon if _ts(r["data"]["completed_ts"]) > dts]
    window_end = _ts(back[0]["data"]["completed_ts"]) if back else None

    # 4) timezone boundary ambiguity
    pe = _ts(bill["data"]["period_end"] + "T23:59:59+00:00")
    ps = _ts(bill["data"]["period_start"] + "T00:00:00+00:00")
    if min(abs(dts - pe), abs(dts - ps)) < timedelta(hours=24) and d["data"]["tz"] != bill["data"]["tz"]:
        conflict("TIMEZONE_BOUNDARY", ["OMS", "CC&B"],
                 f"Disconnect at {d['data']['completed_ts']} ({d['data']['tz']}) sits on the cycle boundary; "
                 f"CC&B period is in {bill['data']['tz']}, so overlap is ambiguous.", C(d, bill))
        return finish("flag_exception", 0.55, "Disconnect falls on a cycle boundary with a timezone mismatch; confirm exact cut-off.", rec_cites)

    # 5) estimated consumption billed after the disconnect
    post = []
    if est:
        post = [r for r in est["data"]["reads"]
                if _ts(r["read_ts"]) > dts and (window_end is None or _ts(r["read_ts"]) < window_end)]
    kwh = sum(r["kwh"] for r in post)
    rate = acct["data"]["rate"]
    rec.update(post_disconnect_kwh=kwh, overbilled_amount=round(kwh * rate, 2))
    if not post:
        return finish("no_action", 0.92,
                      "Bill contains no estimated consumption after the disconnect" +
                      (" (premise was reconnected)." if back else " (already prorated on actual reads)."),
                      rec_cites + C(*back))

    no_oms = sig("NO_OMS_LOOKUP")
    conflict("BILL_AFTER_DISCONNECT", ["OMS", "CC&B"],
             f"Disconnect completed {d['data']['completed_ts']} but {bill['data']['bill_type']} bill was generated"
             + (" (CC&B calc log: OMS lookup not performed)." if no_oms else "."), C(d, bill, *no_oms))
    root = sig("ESTIMATOR_ASSUMED_ACTIVE")
    conflict("ESTIMATE_AFTER_DISCONNECT", ["MDM", "OMS"],
             f"{len(post)} estimated reads ({kwh:.0f} kWh, £{rec['overbilled_amount']:.2f}) fall after the disconnect"
             + ("; the estimator assumed an ACTIVE premise." if root else "."), C(est, d, *root))
    cites = rec_cites + C(est, *no_oms, *root)
    conf = 0.9

    if tickets:
        conflict("COMPLAINT_NO_REVIEW", ["CRM", "CC&B"], "A prior billing complaint exists but billing continued without a review flag.", C(*tickets, bill))
        cites += C(*tickets)

    # CRM hold: structured flag OR free-text agreement the CRM skill interpreted
    flag_holds = [n for n in kind("note") if n["data"]["billing_hold"] and not n["data"]["system_action"]]
    text_holds = [f for f in sig("HOLD_REQUESTED") if f["data"].get("source_table") == "note" and not f["data"].get("system_action")]
    holds = flag_holds + text_holds
    if holds:
        rec["hold_source"] = "structured flag" if flag_holds else f"free-text note ({text_holds[0]['data']['method']} interpretation)"
        conflict("HOLD_NOT_PROPAGATED", ["CRM", "CC&B"],
                 f"CRM records a billing hold ({rec['hold_source']}) but no system action was taken, so CC&B never saw it.",
                 C(*holds, bill))
        cites += C(*holds)

    escal = sig("ESCALATION_RISK")
    if gl and gl["data"]["status"] == "FINAL":
        conflict("REVENUE_POSTED", ["GL", "CRM"],
                 f"Revenue £{gl['data']['amount']:.2f} is FINAL in GL while the bill is disputed; reversal needs a credit note.", C(gl, bill))
        cites += C(gl)
        rec["credit_note_required"] = True
        rec["reg_filing_review"] = bool(holds or escal)
        conf -= 0.05
    if escal:
        cites += C(*escal)

    # customer-stated disconnect date vs OMS
    for cl in sig("CLAIMS_DISCONNECT"):
        cd = cl["data"].get("claimed_date")
        if cd and cl["data"].get("ticket_type") == "BILLING_DISPUTE" and abs((datetime.fromisoformat(cd).date() - dts.date()).days) >= 1:
            conflict("CLAIM_DATE_MISMATCH", ["CRM", "OMS"],
                     f"Customer states disconnect on {cd}; OMS shows {dts.date()}.", C(cl, d))
            conf -= 0.1

    if cn:
        rec["reasons"].append(f"Credit note {rec['existing_credit_note']} already exists: reuse it instead of raising a duplicate.")
        cites += C(cn)

    pre_days = (dts.date() - _ts(bill["data"]["period_start"] + "T00:00:00+00:00").date()).days
    if pre_days < 3:
        return finish("suppress", conf, f"Disconnect occurred {pre_days} day(s) into the cycle; essentially the whole bill is phantom consumption.", cites)
    why = f"Prorate to disconnect date; remove £{rec['overbilled_amount']:.2f} of estimated post-disconnect consumption."
    if d["data"]["reason"] == "NON_PAYMENT":
        why += f" Disconnect was for non-payment; pre-disconnect usage is still owed (balance due £{acct['data']['balance_due']:.2f})."
    return finish("prorate", conf, why, cites)


def narrate(rec: dict, conflicts: list[dict]) -> str:
    """Template rationale; optionally LLM-polished (never alters the action)."""
    text = " ".join(rec["reasons"])
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            from langchain_anthropic import ChatAnthropic
            msg = ChatAnthropic(model="claude-sonnet-5-5", max_tokens=300).invoke(
                "Rewrite in 2 plain sentences for a regulator. Do not add facts or change the action "
                f"'{rec['action']}': {text}")
            text = msg.content if isinstance(msg.content, str) else text
        except Exception:
            pass
    return text


def conflict_agent(state):
    conflicts, rec = recommend(state["facts"], state.get("agent_reports", []))
    rec["rationale"] = narrate(rec, conflicts)
    rec["needs_approval"] = rec["action"] != "no_action" or rec["confidence"] < config.CONFIDENCE_THRESHOLD
    audit.log(state["case_id"], "main_agent", "recommendation",
              dict(rec, conflicts=[c["code"] for c in conflicts],
                   elapsed_s=round(_time.time() - state["started_at"], 2)))
    return {"conflicts": conflicts, "recommendation": rec}
