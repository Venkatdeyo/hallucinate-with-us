# Utilico reconciliation — main agent, skills, MVP, future-proofing and security

> **Current structure:** ONE main agent (`agents/main_agent.py`) orchestrates everything and calls six SQL **skills** (`agents/skills.py`, which call `tools/*_tools.py`). The tables below describe the same six capabilities; read "agent" there as "skill".

## 1. "Returned by CSR for manual handling" — what it is and why it exists

**What happens today (implemented)**
1. CSR opens a case in the Validation tab and clicks **Return — needs manual handling** (with a note).
2. The graph ends the approval path: `final_action = manual_escalation`, the CSM is **never asked** (no `approval_requested` event; covered by `test_override_reject_and_csr_return`).
3. Outputs are still generated; the customer's portal ticket moves to **"With a specialist"** with a neutral message; the audit trail records who returned it and why.
4. CSM view shows "Returned by CSR … no approval needed"; queue status is "↩ Returned to manual".

**Use case.** The CSM's job is to approve a *decision*. Some cases are not decision-ready, so approving them would be rubber-stamping:
- evidence is missing or contradictory (e.g. CUST-1004: disconnect order never completed; CUST-1008: order points at a retired meter id);
- a required source was down (CC&B / MDM / OMS outage → confidence 40%);
- the agents' finding contradicts what the CSR sees in the raw records; or the case needs a field visit / data fix first.
Returning stops bad data reaching the approver and the regulator response, and keeps CSM time for real decisions.

**Known gap (be upfront about it).** "Returned" is currently a dead end: no named owner, no queue, no SLA, no reason code, and the case can't be re-run after the data is fixed. Recommended next step: reason codes (missing data / source outage / disputed finding / needs field visit), an assignee + "Returned" queue, and a **Re-run reconciliation** button that links the new run to the old case.

## 2. Components, use case and MVP

| # | Component | Use case | MVP (smallest useful version) | Plain-SQL equivalent? |
|---|---|---|---|---|
| 1 | Orchestrator | Opens the case, resolves customer→meter from CC&B, logs the plan, starts the 6 readers in parallel | Function that validates the customer and logs `case_opened` | Yes — trivial |
| 2 | CC&B agent | Bill, account, **which upstream checks the bill run skipped** (`bill_calc_log`: OMS lookup / CRM hold = NOT_PERFORMED) | 2 queries (account, latest bill) | **Yes** (3 SELECTs) |
| 3 | MDM agent | Actual vs estimated reads; **why** the estimator ran (assumed ACTIVE premise) | reads for the period; estimation log only when estimates exist | **Yes** (2–3 SELECTs) |
| 4 | OMS agent | Disconnect request/work order, who did it (employee vs contractor), tech notes; meter-id mismatch drill-down | work orders for the customer | Mostly (SELECT + join); **tech notes are free text** |
| 5 | CRM agent | Tickets, notes, customer's own words from the portal; detects holds/claims **written in prose** | tickets + notes with a keyword/LLM classifier | **Partly** — structured fields yes; free text **no** |
| 6 | GL agent | Revenue posted/final, existing credit note (avoid duplicates) | postings + credit notes | **Yes** (2 SELECTs) |
| 7 | Jira agent | Link to an existing engineering ticket instead of duplicating | linked issues, else backlog keyword search | **Yes** |
| 8 | Evidence store | Dedupes, gives each fact an id (E-001…), keeps finding→source lineage, builds the master-data table | list + ids | Yes (a table with lineage columns) |
| 9 | Conflict & recommendation | Deterministic rules → suppress / prorate / flag / no action + confidence; every claim must cite evidence | the 4 core rules (disconnect vs bill, estimates after disconnect, hold, GL final) | Yes — rules can be SQL/rules engine |
| 10 | CSR validation gate | Human checks evidence, sends up or returns | checkbox + button | — (workflow) |
| 11 | CSM approval gate | Approve / override / reject; enforced server-side | one button | — (workflow) |
| 12 | Outputs | Customer summary, exec brief, regulator response, Jira handoff from one evidence base | one template per audience | Yes (templates) |
| 13 | Portal chatbot | Answers from the customer's own data; raises a ticket | 5 intents, deterministic (not an LLM) | Yes |

### Honest answer to "this can be done with SQL"
Largely yes. Of the six "agents", **CC&B, GL and Jira are plain SQL readers** and MDM/OMS are SQL plus one conditional follow-up query. Calling them agents is justified only where they do something SQL cannot:
1. **Free text** (CRM notes, technician notes, customer messages) — e.g. a hold agreed in prose with the structured flag at 0. This is the one genuinely "agentic" capability.
2. **Federation + resilience** — in production these are five different systems/vendors, not one database; each reader isolates credentials and reports PARTIAL/UNAVAILABLE instead of failing the whole case.
3. **Lineage** — every fact/finding is traceable to a source record (needed for the regulator).

**Recommended MVP path.** Phase 1: SQL/warehouse views over the five sources + the rules in #9 + the two human gates + dashboards (no LLM). Phase 2: add the CRM/OMS free-text interpreter (rules → LLM). Phase 3: live-system adapters, event triggers, outage handling. Keep the decision deterministic throughout; an LLM may only extract signals and reword text.

## 3. How to run it
```
./run_all.sh                       # portal :8000, staff dashboard :8501  (or run each manually, see README)
.venv/bin/python -m seed.generate  # reset all mock data
.venv/bin/pytest                   # 40 tests
```
Stack: Python, LangGraph (orchestration, `interrupt()` human gates, SQLite checkpointer), SQLite (6 mock systems + `audit.db` + `portal.db`), Streamlit (staff UI), FastAPI + vanilla JS (customer portal). Logins in README (test-only).

## 4. Future-proofing
- **Adapter boundary:** each system is reached only through `tools/*_tools.py` (fixed, parameterised SELECTs). Swap SQLite for Oracle CC&B views/APIs, MDM and OMS APIs by re-implementing those functions; agents, rules and UI don't change.
- **Stable evidence contract:** `{system, table, record_id, claim, data}` + finding lineage. New sources = new agent + facts; new signals = new rule or new interpreter signal.
- **Interpreter behind one function** (`agents/interpret.py`): rules today, LLM when `ANTHROPIC_API_KEY` is set; LLM output is allow-listed and each quote must exist verbatim in the source text. Swapping model/provider touches one file.
- **Rules versioned and tested:** the 10 scenarios (`seed/scenarios.py`) are regression tests; add every real incident as a scenario.
- **Config flags:** `UTILICO_APPROVE_ALL`, confidence threshold, required-source list.
- **Production swaps:** Postgres checkpointer + audit store, message queue / OMS event as trigger (instead of manual start), OIDC SSO for both UIs, observability (traces, per-agent latency/failure metrics).
- **Cost/latency:** deterministic path runs in ~1–2 s; LLM calls are optional and limited to short free-text snippets.

## 5. Security
**Implemented in the prototype**
| Control | Where |
|---|---|
| Agents are read-only on all 6 business DBs: OS-level `mode=ro` open, `PRAGMA query_only`, fixed SELECT tools only (no model-written SQL) | `tools/db.py`; test `test_business_dbs_reject_writes` |
| Append-only audit log (UPDATE/DELETE blocked by triggers); every query, recommendation, validation and approval logged with actor | `seed/generate.py`, `agents/audit.py` |
| Separation of duties: CSR can't approve, CSM can't validate or skip CSR; enforced in `workflow.py` **and** the graph nodes, and the stage is checked before resuming | `tests/test_scenarios.py::test_roles_enforced` |
| Login on staff dashboard; switching CSR↔CSM forces re-login; credentials are role-bound; passwords PBKDF2-hashed | `auth.py`, `app.py` |
| Customer portal: session cookie (HttpOnly, SameSite=Lax); customer id comes from the session, never from the request, so a customer only sees their own data | `portal/server.py` |
| Customer never sees internal evidence: portal gets only the neutral summary, evidence ids stripped, and only **after** CSM approval | `agents/outputs.py` |
| LLM safety (when enabled): signals allow-listed, quotes must exist in the source text, decisions stay deterministic so injected text can't change the action | `agents/interpret.py` |
| Chat/ticket text rendered with HTML-escaping (XSS) | `portal/static/index.html` |

**NOT done — required before any real data/production**
- **Transport + identity:** no TLS (apps bind to `0.0.0.0` over plain HTTP); no SSO/MFA; shared demo passwords; no lockout/rate-limiting; portal sessions are in-memory with no expiry and no `Secure` flag; no CSRF tokens; hard-coded salt.
- **Data protection:** PII (names, usage, notes, customer text) stored unencrypted in SQLite files incl. checkpoints; no field-level encryption, retention or deletion policy (GDPR/UK-GDPR); no data-minimisation for what reaches the LLM — **enabling the LLM sends customer/CRM text to an external provider**; needs a DPA, redaction of identifiers, and approval.
- **Audit integrity:** triggers stop casual edits but anyone with write access to the file can drop them; need hash-chaining or WORM storage and a separate DB identity.
- **Authorisation:** only two roles, no per-case assignment, no CSM limit/thresholds (e.g. high-value approvals needing a second approver), no admin/audit-reader role.
- **Service credentials:** real systems need least-privilege read-only service accounts, secrets in a vault, network segmentation (the portal must not be able to reach the business DBs directly; it currently imports the same tools).
- **Abuse controls:** portal ticket flooding, prompt-injection testing, input length caps, malware/PII scanning of attachments (none supported yet).
- **Regulatory:** the regulator response is generated text — legal review before sending; record retention rules.
