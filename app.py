"""Staff dashboard (CSR + CSM).  streamlit run app.py
CSR: runs/inspects cases, validates evidence, sends to CSM.   CSM: approves / overrides / rejects."""
import pandas as pd
import streamlit as st

import auth
import portal_store
import ui
import workflow
from agents import audit
from seed.master import BY_CUSTOMER
from seed.scenarios import BY_CUSTOMER as SCEN

st.set_page_config(page_title="Utilico Dispute Reconciliation", page_icon=str(ui.ASSETS / "icon.svg"), layout="wide")
st.logo(str(ui.ASSETS / "logo.svg"), icon_image=str(ui.ASSETS / "icon.svg"), size="large")

ACTION_LABEL = {"suppress": "Suppress bill", "prorate": "Prorate bill", "no_action": "Bill is valid",
                "flag_exception": "Flag exception", "manual_escalation": "Manual escalation"}
STATUS_LABEL = {"AWAITING_CSR": "⏳ Awaiting CSR validation", "AWAITING_CSM": "⏸ Awaiting CSM approval",
                "COMPLETE": "✅ Complete", "RETURNED": "↩ Returned to manual", "RUNNING": "… Running"}
SYS_ICON = {"CC&B": "🧾", "MDM": "📟", "OMS": "🔧", "CRM": "💬", "GL": "💰", "JIRA": "🎫"}


@st.cache_resource
def graph():
    return workflow.get_graph()


def login_screen():
    ui.inject(login=True)
    _, mid, _ = st.columns([1, 1.15, 1])
    with mid, st.container(border=True, key="loginbox"):
        st.markdown(f'<div class="loginhead">{ui.img("logo.svg", 56)}</div>', unsafe_allow_html=True)
        st.title("Staff sign in")
        st.caption("Dispute reconciliation workspace for Customer Service teams")
        role = st.radio("Sign in as", ["CSR", "CSM"], horizontal=True,
                        index=["CSR", "CSM"].index(st.session_state.get("login_role", "CSR")),
                        help="CSR validates evidence. CSM gives final approval.")
        if st.session_state.get("login_role") and st.session_state["login_role"] != role:
            st.session_state["login_role"] = role
        with st.form("login"):
            u = st.text_input("Username", autocomplete="username")
            p = st.text_input("Password", type="password", autocomplete="current-password")
            if st.form_submit_button("Sign in", type="primary", use_container_width=True):
                user = auth.verify_staff(u, p, role)
                if user:
                    st.session_state.user = user
                    st.session_state.pop("view_radio", None)
                    st.session_state.pop("case", None)
                    st.rerun()
                st.error(f"Wrong username or password for the {role} view.")
    st.markdown('<div class="loginfoot">🔒 Authorised staff only · all actions are logged</div>', unsafe_allow_html=True)
    st.stop()


if "user" not in st.session_state:
    login_screen()
user = st.session_state.user
role = user["role"]
ui.inject()
ui.brand_bar("Billing dispute reconciliation", user["name"], role)

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.caption(f"Signed in: **{user['name']}** · {role}")
    view = st.radio("View", ["CSR", "CSM"], index=0 if role == "CSR" else 1, horizontal=True, key="view_radio")
    if view != role:  # toggling views requires signing in as that role
        st.session_state.pop("user")
        st.session_state["login_role"] = view
        st.rerun()
    if st.button("Sign out", use_container_width=True):
        for k in ("user", "view_radio", "case"):
            st.session_state.pop(k, None)
        st.rerun()
    st.divider()
    if role == "CSR":
        st.subheader("New mock case")
        opts = {f"{c['customer_id']} · {c['name']} — {SCEN[c['customer_id']]['title'][:48]}": c["customer_id"] for c in BY_CUSTOMER.values()}
        cust = opts[st.selectbox("Customer / scenario", list(opts))]
        trigger = st.selectbox("Trigger", ["csr_request", "crm_dispute", "oms_disconnect", "pre_bill"])
        with st.expander("🧪 Test only: simulate system outage"):
            # key changes after every run, so the selection always resets to "no outage"
            down = st.multiselect("Systems to treat as DOWN", ["ccb", "mdm", "oms", "crm", "gl", "jira"],
                                  key=f"down{st.session_state.get('run_n', 0)}")
            if down:
                st.warning(f"Next run will simulate: {', '.join(down)}")
        if st.button("🔎 Run reconciliation", type="primary", use_container_width=True):
            with st.spinner("Main agent running 6 SQL skills (CC&B, MDM, OMS, CRM, GL, Jira)…"):
                cid, _, _ = workflow.start_case(cust, trigger, down)
            st.session_state.case = cid
            st.session_state.run_n = st.session_state.get("run_n", 0) + 1
            st.rerun()
    else:
        st.info("CSM view: you approve cases that a CSR has validated.")
    if st.button("🔄 Refresh", use_container_width=True):
        st.rerun()

# ------------------------------------------------------------------ queue
@st.fragment(run_every=5)   # queue re-renders itself every 5 s, so new portal tickets and status changes appear without clicking
def queue_view():
    cases = workflow.list_cases()
    n = lambda s: sum(1 for c in cases if c["status"] == s)  # noqa: E731
    st.header("Case queue" if role == "CSR" else "Approval queue")
    m = st.columns(4)
    m[0].metric("Awaiting CSR validation", n("AWAITING_CSR"))
    m[1].metric("Awaiting CSM approval", n("AWAITING_CSM"))
    m[2].metric("Complete", n("COMPLETE"))
    m[3].metric("Returned to manual", n("RETURNED"))

    unstarted = portal_store.disputes(unstarted=True)
    if unstarted and role == "CSR":
        st.subheader("📥 Customer disputes not yet picked up")
        for d in unstarted:
            a, b = st.columns([5, 1])
            a.write(f"**{d['dispute_id']}** · {d['customer_id']} · {d['channel']} — {d['category']}: “{d['description'][:90]}”")
            if b.button("Start", key=d["dispute_id"]):
                with st.spinner("Main agent gathering evidence…"):
                    cid, _, _ = workflow.start_case(d["customer_id"], "customer_portal", dispute_id=d["dispute_id"])
                st.session_state.case = cid
                st.rerun()

    show = st.radio("Show", ["Needs my action", "All"], horizontal=True)
    mine = "AWAITING_CSR" if role == "CSR" else "AWAITING_CSM"
    rows = [c for c in cases if show == "All" or c["status"] == mine]
    if not rows:
        waiting = n("AWAITING_CSR")
        st.success("Nothing waiting for you." if show != "All" else "No cases yet — run one from the sidebar or raise a dispute in the customer portal.")
    if role == "CSM" and show != "All" and not rows and n("AWAITING_CSR"):
        st.warning(f"{n('AWAITING_CSR')} case(s) are still waiting for a CSR to validate them. "
                   "A CSR needs to validate them first; they will then appear here for approval.")
    for c in rows[:30]:
        cols = st.columns([2.2, 1.6, 1.8, 1.3, 1.5, 1])
        src = f"🌐 {c['dispute_id']}" if c["dispute_id"] else "🧪 mock"
        cols[0].write(f"**{c['customer_id']}** · {BY_CUSTOMER[c['customer_id']]['name']}")
        cols[1].write(src)
        cols[2].write(STATUS_LABEL[c["status"]])
        cols[3].write(ACTION_LABEL[c["action"]])
        cols[4].write(f"{c['confidence']:.0%} · £{c['amount']:,.2f}")
        if c.get("comment"):
            cols[0].caption(f"💬 “{c['comment'][:80]}{'…' if len(c['comment']) > 80 else ''}”")
        if cols[5].button("Open", key=c["case_id"]):
            st.session_state.case = c["case_id"]
            st.rerun()
    st.caption("🔄 Live: refreshes every 5 seconds")


case_id = st.session_state.get("case")
if not case_id:
    queue_view()
    st.stop()

# ------------------------------------------------------------------ case detail
vals, pending = workflow.load(case_id)
if not vals.get("recommendation"):
    st.error("Case not found or still running.")
    st.session_state.pop("case")
    st.stop()
rec, facts, conflicts = vals["recommendation"], vals["facts"], vals["conflicts"]
status = workflow.status_of(vals, pending)
c = BY_CUSTOMER[vals["customer_id"]]
done = bool(vals.get("outputs"))

@st.fragment(run_every=5)   # if another user moves this case on (e.g. CSR validates), refresh this view
def _watch(cid, current):
    if workflow.status_of(*workflow.load(cid)) != current:
        st.rerun()


_watch(case_id, status)
if st.button("← Back to queue"):
    st.session_state.pop("case")
    st.rerun()
st.header(f"{c['name']} — {vals['customer_id']}")
st.caption(f"Case {case_id} · Meter {vals['meter_id']} · Account {c['account_id']} · trigger: {vals['trigger']}"
           + (f" · customer ticket {vals['dispute_id']}" if vals.get("dispute_id") else ""))

steps = [("1 · Main agent gathers evidence", True),
         ("2 · CSR validates", status != "AWAITING_CSR"),
         ("3 · CSM approves", status in ("COMPLETE",)),
         ("4 · Outputs & customer update", done)]
st.markdown(" &nbsp;→&nbsp; ".join(f"{'✅' if ok else '⚪'} {'**'+t+'**' if ok else t}" for t, ok in steps))

m = st.columns(5)
m[0].metric("Recommendation", ACTION_LABEL[vals.get("final_action") or rec["action"]])
m[1].metric("Confidence", f"{rec['confidence']:.0%}")
m[2].metric("Phantom billing", f"£{rec['overbilled_amount']:,.2f}")
m[3].metric("Skills", f"{sum(1 for r in vals['agent_reports'] if r['status'] == 'OK')}/{len(vals['agent_reports'])} OK")
m[4].metric("Status", STATUS_LABEL[status].split(' ', 1)[1])
if vals.get("simulate_outage"):
    st.error(f"🧪 TEST RUN: this case was executed with a simulated outage of {', '.join(vals['simulate_outage']).upper()}. "
             "Agent data gaps below are expected, not real failures. Run a new case without outages for a normal result.")
flags = []
if rec["credit_note_required"]: flags.append("GL credit note required")
if rec["reg_filing_review"]: flags.append("Regulatory filing review")
if rec["gaps"]: flags.append("Data gaps: " + " ".join(rec["gaps"]))
if flags: st.warning(" · ".join(flags))

review_label = "✋ Validation" if role == "CSR" else "✋ Approval"
t_cust, t_sum, t_ag, t_conf, t_ev, t_rev, t_out, t_aud = st.tabs(
    ["🗣 Customer ticket", "📋 Summary", "🛠 Skills", "⚠️ Conflicts", "🔎 Evidence", review_label, "📄 Outputs", "🧾 Audit trail"])

with t_cust:
    d = portal_store.get(vals["dispute_id"]) if vals.get("dispute_id") else None
    if not d:
        st.info("This case was not raised by a customer ticket (mock / CSR-initiated), so there is no customer comment to show.")
    else:
        a, b, c3, c4 = st.columns(4)
        a.metric("Ticket", d["dispute_id"])
        b.metric("Channel", d["channel"].replace("_", " "))
        c3.metric("Topic", d["category"])
        c4.metric("Customer sees", portal_store.STATUS_LABEL[d["status"]])
        st.caption(f"Submitted {d['created_ts'].replace('T', ' ')} UTC by {c['name']} ({d['customer_id']})")
        st.markdown("**Customer comment (verbatim)**")
        st.info(d["description"])
        tr = portal_store.transcript(d)
        if tr:
            st.markdown(f"**Full chatbot conversation ({sum(1 for m in tr if m['role'] == 'customer')} customer messages)**")
            for m in tr:
                with st.chat_message("user" if m["role"] == "customer" else "assistant"):
                    st.write(m["text"])
                    st.caption(m["ts"][11:19])
        sigs = [f for f in facts if f["data"].get("kind") == "finding" and f["data"].get("source_table") == "portal"]
        if sigs:
            st.markdown("**Signals the CRM skill read from the customer's words**")
            st.dataframe(pd.DataFrame([dict(Signal=f["data"]["signal"], Quote=f["data"].get("quote"),
                                            Customer_stated_date=f["data"].get("claimed_date") or "", Evidence=f["id"]) for f in sigs]),
                         hide_index=True, use_container_width=True)

with t_sum:
    st.subheader("What we found")
    st.write(rec["rationale"])
    st.caption("Cited evidence: " + ", ".join(rec["citations"]))
    st.subheader("Master data (cross-system keys)")
    st.dataframe(pd.DataFrame(vals.get("master_refs", [])).rename(columns=str.title), hide_index=True, use_container_width=True)
    cols = st.columns(6)
    for col, s in zip(cols, ["CC&B", "MDM", "OMS", "CRM", "GL", "JIRA"]):
        with col:
            st.markdown(f"**{SYS_ICON[s]} {s}**")
            for f in [f for f in facts if f["system"] == s and f["table"] != "finding"][:3]:
                st.caption(f"`{f['id']}` {f['claim']}")

with t_ag:
    st.caption("The main agent called these SQL skills in parallel. Each reports its queries, status and data gaps.")
    for r in vals.get("agent_reports", []):
        badge = {"OK": "🟢", "PARTIAL": "🟠", "UNAVAILABLE": "🔴"}[r["status"]]
        with st.expander(f"{badge} {r['system']} skill — {r['status']} · {r['facts']} facts · {r['findings']} findings · {len(r['steps'])} queries",
                         expanded=r["status"] != "OK"):
            for g in r["gaps"]: st.error(g)
            if r["steps"]:
                st.dataframe(pd.DataFrame([dict(Tool=x["tool"], Args=", ".join(map(str, x["args"])), Rows=x["rows"]) for x in r["steps"]]),
                             hide_index=True, use_container_width=True)
            fnd = [f for f in facts if f["system"] == r["system"] and f["table"] == "finding"]
            if fnd:
                st.markdown("**Findings (interpreted, cited)**")
                st.dataframe(pd.DataFrame([dict(ID=f["id"], Signal=f["data"]["signal"], Quote=f["data"].get("quote") or "",
                                                Method=f["data"]["method"], Derived_from=", ".join(f.get("derived_from", []))) for f in fnd]),
                             hide_index=True, use_container_width=True)

with t_conf:
    if not conflicts:
        st.success("No cross-system conflicts. Systems agree.")
    for k in conflicts:
        with st.container(border=True):
            st.markdown(f"**{k['code'].replace('_', ' ').title()}** — {' ↔ '.join(k['systems'])}")
            st.write(k["description"])
            st.caption("Evidence: " + ", ".join(k["citations"]))

with t_ev:
    sel = st.multiselect("Systems", list(SYS_ICON), default=list(SYS_ICON))
    df = pd.DataFrame([dict(ID=f["id"], System=f["system"], Table=f["table"], Record=f["record_id"], Claim=f["claim"])
                       for f in facts if f["system"] in sel])
    st.dataframe(df, hide_index=True, use_container_width=True)
    pick_e = st.selectbox("Inspect raw source record", [f["id"] for f in facts if f["system"] in sel] or [""])
    raw = next((f for f in facts if f["id"] == pick_e), None)
    if raw is not None:
        st.json({k: v for k, v in raw["data"].items() if k not in ("reads", "steps")}
                | ({"reads": f"{len(raw['data']['reads'])} rows"} if "reads" in raw["data"] else {}))

with t_rev:
    val, ap = vals.get("validation") or {}, vals.get("approval") or {}
    # ------------------------------------------------ CSR view: validation only; no CSM controls exist here
    if role == "CSR":
        if status == "AWAITING_CSR":
            st.subheader("Validate the main agent's findings")
            st.write(f"The main agent recommends **{ACTION_LABEL[rec['action']]}** at {rec['confidence']:.0%} confidence. "
                     "Check the evidence, then send it to the CSM for approval.")
            k = case_id
            c1 = st.checkbox("I reviewed every skill's status, findings and data gaps", key=f"c1{k}")
            c2 = st.checkbox("I spot-checked the cited evidence against the raw records", key=f"c2{k}")
            c3 = st.checkbox("Customer, meter and bill identifiers match across systems", key=f"c3{k}")
            comment = st.text_area("Note to the CSM (logged in the audit trail)", key=f"cm{k}")
            a, b = st.columns(2)
            if a.button("✅ Validate & send to CSM", type="primary", disabled=not (c1 and c2 and c3), use_container_width=True):
                workflow.csr_validate(case_id, user, True, comment, dict(reviewed=c1, spot_checked=c2, ids_match=c3))
                st.rerun()
            if b.button("↩ Return — needs manual handling", use_container_width=True):
                workflow.csr_validate(case_id, user, False, comment or "Returned by CSR")
                st.rerun()
        elif status == "AWAITING_CSM":
            st.success(f"✅ Validated by **{val.get('user')}** and sent to the CSM for approval.")
            if val.get("comment"): st.caption(f"Your note: {val['comment']}")
            st.info("Only the CSM can approve. You'll see the final outcome here once decided.")
        elif status == "RETURNED":
            st.warning(f"Returned for manual handling by {val.get('user')}: {val.get('comment')}")
        else:
            st.success(f"{ap.get('status', '').title()} by CSM **{ap.get('user')}** → final action: {ACTION_LABEL[vals['final_action']]}")
            if ap.get("comment"): st.caption(f"CSM comment: {ap['comment']}")
    # ------------------------------------------------ CSM view: approval enabled once a CSR has validated
    else:
        if status == "AWAITING_CSR":
            st.warning("**Not ready for approval: a CSR has not validated this case yet.** Approval unlocks automatically after validation.")
            st.markdown("**To unblock it:**\n1. Switch the view to **CSR** (sidebar) and sign in with a CSR account\n"
                        "2. Open this case → **Validation** tab → tick the 3 checks → **Validate & send to CSM**\n"
                        "3. Switch back to **CSM** and sign in — the approve controls will be enabled.")
            st.button("Submit decision", disabled=True, help="Enabled after CSR validation")
        elif status == "AWAITING_CSM":
            st.subheader("Approve this case")
            st.success(f"Validated by **{val.get('user')}**" + (f" — “{val['comment']}”" if val.get("comment") else ""))
            st.write(f"The main agent recommends **{ACTION_LABEL[rec['action']]}** at {rec['confidence']:.0%} confidence "
                     f"(phantom billing £{rec['overbilled_amount']:,.2f}).")
            choice = st.radio("Decision", ["approve", "override", "reject"], horizontal=True,
                              format_func=lambda x: {"approve": "✅ Approve", "override": "✏️ Override", "reject": "⛔ Reject → manual"}[x])
            new_action = None
            if choice == "override":
                new_action = st.selectbox("Use this action instead", ["suppress", "prorate", "no_action", "flag_exception"], format_func=ACTION_LABEL.get)
            comment = st.text_area("Comment (logged in the audit trail)", key=f"mc{case_id}")
            if st.button("Submit decision", type="primary"):
                workflow.csm_decide(case_id, user, choice, new_action, comment)
                st.rerun()
        elif status == "RETURNED":
            st.warning(f"Returned by CSR {val.get('user')} for manual handling; no approval needed.")
        else:
            st.success(f"{ap.get('status', '').title()} by **{ap.get('user')}** → final action: {ACTION_LABEL[vals['final_action']]}")
            if ap.get("comment"): st.caption(f"Comment: {ap['comment']}")

with t_out:
    if not done:
        st.info("Outputs are generated after the CSM decides.")
    else:
        o = vals["outputs"]
        tabs = st.tabs(["Customer summary", "Executive brief", "Regulator response", "Jira handoff"])
        for t, k in zip(tabs, ("customer_summary", "executive_brief", "regulator_response", "jira_handoff")):
            with t:
                st.text_area(k, o[k], height=320, label_visibility="collapsed", key=f"{case_id}{k}")
                st.download_button("Download", o[k], file_name=f"{case_id}_{k}.txt", key=f"d{case_id}{k}")
        if vals.get("dispute_id"):
            st.success(f"Customer-facing update published to ticket {vals['dispute_id']} in the customer portal.")

with t_aud:
    tr = audit.trail(case_id)
    st.dataframe(pd.DataFrame([dict(Time=e["ts"][11:19], Actor=e["actor"], Event=e["event"], Detail=e["detail"][:200]) for e in tr]),
                 hide_index=True, use_container_width=True)
