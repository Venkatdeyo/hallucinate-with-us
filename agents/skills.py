"""Six read-only SKILLS. A skill is a tool the MAIN AGENT calls: it runs the SQL (via tools/*_tools.py)
for one system and returns cited facts. Skills do not reason or call each other.
  * conditional follow-up queries (e.g. estimation log only when estimates exist)
  * text signals via agents/interpret.py (CRM / OMS free text -> cited findings)
  * self-reporting: status (OK/PARTIAL/UNAVAILABLE), queries run, data gaps
Every fact/finding carries {system, table, record_id, claim, data} so it traces to raw data."""
import sqlite3

import portal_store
from agents import audit
from agents.interpret import interpret
from seed.master import PERIOD_END, PERIOD_START
from tools import ccb_tools, crm_tools, gl_tools, jira_tools, mdm_tools, oms_tools


class SystemUnavailable(Exception):
    pass


class Ctx:
    def __init__(self, state, skill, label, system):
        self.state, self.skill, self.label, self.system = state, skill, label, system
        self.evidence, self.trace, self.gaps, self.ok = [], [], [], 0

    def q(self, name, fn, *args):
        """One read-only tool call: outage check, trace, audit."""
        if self.system in (self.state.get("simulate_outage") or []):
            raise SystemUnavailable("simulated outage")
        try:
            rows = fn(*args)
        except sqlite3.Error as e:
            raise SystemUnavailable(str(e))
        self.ok += 1
        self.trace.append(dict(tool=name, args=list(args), rows=len(rows)))
        audit.log(self.state["case_id"], self.skill, "query", dict(tool=name, params=list(args), rows=len(rows)))
        return rows

    def fact(self, table, record_id, claim, **data):
        key = f"{self.label}:{table}:{record_id}"
        self.evidence.append(dict(system=self.label, table=table, record_id=record_id, claim=claim, key=key, data=data))
        return key

    def finding(self, signal, claim, refs, quote=None, method="rule", **data):
        rid = f"{signal}@{refs[0].split(':', 2)[-1]}"
        self.evidence.append(dict(system=self.label, table="finding", record_id=rid, claim=claim,
                                  key=f"{self.label}:finding:{rid}",
                                  data=dict(kind="finding", signal=signal, quote=quote, method=method,
                                            refs=refs, skill=self.skill, **data)))

    def interpret(self, text, domain, key, label, **extra):
        for s in interpret(text, domain):
            self.finding(s["signal"], f"{label}: {s['signal']} — \"{s['quote']}\"", [key], quote=s["quote"],
                         method=s["method"], confidence=s["confidence"], claimed_date=s.get("claimed_date"), **extra)


def _run(state, skill, label, system, body):
    c = Ctx(state, skill, label, system)
    status = "OK"
    try:
        body(c)
    except SystemUnavailable as e:
        status = "PARTIAL" if c.ok else "UNAVAILABLE"
        c.gaps.append(f"{label} query failed ({e}); data from this system is "
                      f"{'incomplete' if c.ok else 'missing'}.")
    n_find = sum(1 for e in c.evidence if e["table"] == "finding")
    report = dict(skill=skill, system=label, status=status, steps=c.trace, gaps=c.gaps,
                  facts=len(c.evidence) - n_find, findings=n_find)
    audit.log(state["case_id"], skill, "skill_report",
              dict(status=status, steps=len(c.trace), facts=report["facts"], findings=n_find, gaps=c.gaps))
    return {"raw_evidence": c.evidence, "agent_reports": [report]}


# ---------------------------------------------------------------- CC&B
def _ccb(c):
    cid = c.state["customer_id"]
    for a in c.q("get_account", ccb_tools.get_account, cid):
        c.fact("account", a["account_id"],
               f"Account {a['account_id']} is {a['status']} (premise {a['premise_status']}) on meter {a['meter_id']}; rate £{a['rate']}/kWh.",
               kind="account", **a)
    for b in c.q("get_bills", ccb_tools.get_bills, cid):
        bk = c.fact("bill", b["bill_id"],
                    f"Bill {b['bill_id']} ({b['bill_type']}, {b['period_start']}..{b['period_end']}) "
                    f"billed {b['kwh']:.0f} kWh = £{b['amount']:.2f}.", kind="bill", **b)
        # drill-down: how was this bill calculated, and which upstream checks ran?
        log = c.q("get_calc_log", ccb_tools.get_calc_log, b["bill_id"])
        lk = c.fact("bill_calc_log", b["bill_id"],
                    "Bill calculation steps: " + "; ".join(f"{r['step']}={r['result']}" for r in log) + ".",
                    kind="calc_log", steps=log)
        for r in log:
            if r["result"] == "NOT_PERFORMED":
                c.finding(f"NO_{r['step']}", f"CC&B never ran {r['step']} before generating the bill.", [lk, bk])
        break  # latest bill only


# ---------------------------------------------------------------- MDM
def _mdm(c):
    cid = c.state["customer_id"]
    meters = c.q("get_meters", mdm_tools.get_meters, cid)
    keys = [c.fact("meter", m["meter_id"], f"Meter {m['meter_id']} status {m['status']}.", kind="meter", **m) for m in meters]
    if len(meters) > 1:
        c.finding("MULTIPLE_METERS", f"Customer has {len(meters)} meter records in MDM (one retired): identifier drift risk.", keys)
    reads = c.q("get_reads", mdm_tools.get_reads, cid, PERIOD_START, PERIOD_END)
    est = [r for r in reads if r["read_type"] == "ESTIMATED"]
    act = [r for r in reads if r["read_type"] == "ACTUAL"]
    if act:
        c.fact("read", f"{act[0]['read_id']}..{act[-1]['read_id']}", f"{len(act)} ACTUAL reads, last at {act[-1]['read_ts']}.",
               kind="actual_reads", reads=act, last_ts=act[-1]["read_ts"])
    if est:
        ek = c.fact("read", f"{est[0]['read_id']}..{est[-1]['read_id']}",
                    f"{len(est)} ESTIMATED reads from {est[0]['read_ts']} "
                    f"({sum(r['kwh'] for r in est):.0f} kWh, reason {est[0]['estimation_reason']}).",
                    kind="estimated_reads", reads=est)
        # adaptive drill-down: only when estimates exist, ask WHY the estimator produced them
        for e in c.q("get_estimation_log", mdm_tools.get_estimation_log, cid):
            lk = c.fact("estimation_log", e["est_id"],
                        f"Estimation {e['est_id']}: {e['algorithm']}, premise status assumed {e['premise_status_assumed']} ({e['reason']}).",
                        kind="estimation_log", **e)
            if e["premise_status_assumed"] == "ACTIVE":
                c.finding("ESTIMATOR_ASSUMED_ACTIVE",
                          "Estimator assumed an ACTIVE premise; it has no disconnect awareness (root cause).", [lk, ek])


# ---------------------------------------------------------------- OMS
def _oms(c):
    cid, expected = c.state["customer_id"], c.state["meter_id"]
    for r in c.q("get_requests", oms_tools.get_requests, cid):
        c.fact("disconnection_request", r["request_id"],
               f"Disconnection request {r['request_id']} ({r['reason']}, {r['status']}) via {r['channel']} by {r['requested_by']} on {r['requested_ts'][:10]}.",
               kind="disconnect_request", **r)
    crew_seen = set()
    for w in c.q("get_work_orders", oms_tools.get_work_orders, cid):
        when = w["completed_ts"] or f"scheduled {w['scheduled_ts']}"
        wk = c.fact("work_order", w["wo_id"],
                    f"{w['type']} order {w['wo_id']} is {w['status']} ({when}, tz {w['tz']}, reason {w['reason']}) "
                    f"on meter {w['meter_id']}, assigned to {w['assigned_to']}.", kind="work_order", **w)
        c.interpret(w["tech_notes"], "oms", wk, f"Technician note on {w['wo_id']}", source_table="work_order")
        if w["assigned_to"] and w["assigned_to"] not in crew_seen:   # who did the work: employee or contractor?
            crew_seen.add(w["assigned_to"])
            for p in c.q("get_crew", oms_tools.get_crew, w["assigned_to"]):
                c.fact("crew", p["staff_id"], f"{p['staff_id']} {p['name']} is a {p['type']} ({p['org']}).", kind="crew", **p)
        if w["meter_id"] != expected:   # adaptive drill-down: identifier disagrees with CC&B
            for h in c.q("get_asset_history", oms_tools.get_asset_history, w["meter_id"]):
                hk = c.fact("asset_history", h["meter_id"],
                            f"Meter {h['meter_id']} is {h['status']} (removed {h['removed_ts']}, replaced by {h['replaced_by']}).",
                            kind="asset_history", **h)
                if h["status"] == "REMOVED":
                    c.finding("METER_RETIRED",
                              f"OMS order targets retired meter {h['meter_id']} (replaced by {h['replaced_by']}); "
                              "the live meter may not have been disconnected.", [wk, hk], replaced_by=h["replaced_by"])


# ---------------------------------------------------------------- CRM
def _crm(c):
    cid = c.state["customer_id"]
    for t in c.q("get_tickets", crm_tools.get_tickets, cid):
        tk = c.fact("ticket", t["ticket_id"],
                    f"{t['type']} ticket {t['ticket_id']} ({t['status']}, {t['opened_ts'][:10]}): {t['narrative']}",
                    kind="ticket", **t)
        c.interpret(t["narrative"], "crm", tk, f"Ticket {t['ticket_id']}", source_table="ticket", ticket_type=t["type"])
    for n in c.q("get_notes", crm_tools.get_notes, cid):
        flag = "BILLING HOLD flag" if n["billing_hold"] else "free-text note"
        nk = c.fact("note", n["note_id"],
                    f"{flag} on {n['ticket_id']} by {n['author_id']}: \"{n['text']}\" (system action taken: {bool(n['system_action'])}).",
                    kind="note", **n)
        c.interpret(n["text"], "crm", nk, f"Note {n['note_id']}", source_table="note",
                    system_action=bool(n["system_action"]), structured_hold_flag=bool(n["billing_hold"]))
    # customer-portal intake: what the customer actually typed (free text -> cited signals)
    mine = c.state.get("dispute_id")
    for d in c.q("get_portal_disputes", crm_tools.get_portal_disputes, cid):
        if mine and d["dispute_id"] != mine:
            continue
        pk = c.fact("portal_dispute", d["dispute_id"],
                    f"Customer portal dispute {d['dispute_id']} via {d['channel']} ({d['category']}): {d['description']}",
                    kind="portal_dispute", **d)
        said = [m["text"] for m in portal_store.transcript(d) if m["role"] == "customer" and m["text"] != d["description"]]
        c.interpret(" ".join([d["description"], *said]), "crm", pk, f"Portal dispute {d['dispute_id']}", source_table="portal",
                    ticket_type="BILLING_DISPUTE")


# ---------------------------------------------------------------- GL
def _gl(c):
    cid = c.state["customer_id"]
    for p in c.q("get_postings", gl_tools.get_postings, cid):
        c.fact("posting", p["posting_id"], f"Revenue £{p['amount']:.2f} for {p['bill_id']} posted, status {p['status']}.",
               kind="posting", **p)
    for n in c.q("get_credit_notes", gl_tools.get_credit_notes, cid):
        c.fact("credit_note", n["credit_note_id"],
               f"Credit note {n['credit_note_id']} £{n['amount']:.2f} is {n['status']} (by {n['created_by']}).",
               kind="credit_note", **n)


# ---------------------------------------------------------------- Jira
def _jira(c):
    cid = c.state["customer_id"]
    issues = c.q("get_linked_issues", jira_tools.get_linked_issues, cid)
    if not issues:   # adaptive: nothing linked -> search the backlog for the known failure pattern
        issues = c.q("search_issues", jira_tools.search_issues, "disconnect")
    for i in issues:
        c.fact("issue", i["issue_key"], f"Jira {i['issue_key']} ({i['status']}, {i['priority']}, {i['relation']}): {i['summary']}",
               kind="jira_issue", **i)


def ccb_skill(state): return _run(state, "ccb_skill", "CC&B", "ccb", _ccb)
def mdm_skill(state): return _run(state, "mdm_skill", "MDM", "mdm", _mdm)
def oms_skill(state): return _run(state, "oms_skill", "OMS", "oms", _oms)
def crm_skill(state): return _run(state, "crm_skill", "CRM", "crm", _crm)
def gl_skill(state): return _run(state, "gl_skill", "GL", "gl", _gl)
def jira_skill(state): return _run(state, "jira_skill", "JIRA", "jira", _jira)


# Registry the main agent plans from (keyed by system id; the main agent reads it at call time).
SKILLS = {
    "ccb": dict(label="CC&B", fn=ccb_skill, description="account, latest bill, bill calculation log (skipped upstream checks)"),
    "mdm": dict(label="MDM", fn=mdm_skill, description="meters, actual vs estimated reads, estimation log"),
    "oms": dict(label="OMS", fn=oms_skill, description="disconnect requests, work orders, crew, asset history, technician notes"),
    "crm": dict(label="CRM", fn=crm_skill, description="tickets, notes, customer-portal disputes (free-text signals)"),
    "gl": dict(label="GL", fn=gl_skill, description="postings and credit notes"),
    "jira": dict(label="JIRA", fn=jira_skill, description="linked or related engineering issues"),
}
