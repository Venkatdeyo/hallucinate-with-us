# Data model & master data

Six independent SQLite files (`data/*.db`), all generated from `seed/master.py` + `seed/scenarios.py`.
Agents open them read-only. `audit.db` is the only writable store.

| Case-study master data | Owning system / table.column | Links to |
|---|---|---|
| Customer # | CC&B `account.customer_id` (replicated in MDM, OMS, CRM, GL) | all systems |
| Meter # | CC&B `account.meter_id`; MDM `meter.meter_id`; OMS `work_order.meter_id` | OMS `asset_history` explains legacy/retired ids |
| Employee / Contractor ID | OMS `crew.staff_id` (type EMPLOYEE/CONTRACTOR); used in OMS `work_order.assigned_to`, `disconnection_request.requested_by`; CRM `note.author_id`, `ticket.owner_id`; GL `credit_note.created_by` | one shared id space |
| Disconnection request # | OMS `disconnection_request.request_id` | OMS `work_order.request_id` |
| Dispute ticket # | CRM `ticket.ticket_id` (type BILLING_DISPUTE) | CRM `ticket.jira_ref` |
| GL credit note # | GL `credit_note.credit_note_id` (DRAFT/POSTED) | GL `bill_id` → CC&B `bill.bill_id` |
| Jira ticket # | Jira `issue.issue_key` (+ `issue_link` per customer) | CRM `ticket.jira_ref` |
| Bill # / GL posting # | CC&B `bill.bill_id`; GL `posting.posting_id` | posting.bill_id → bill |

Ownership of some tables was marked "?" in the case study; here: employee/contractor master lives in OMS (assumption, to confirm).

## Evidence the case needs, and where it is captured
- Disconnect timestamp, status, who did it, technician notes → OMS `work_order`
- Actual vs estimated reads; **why** the estimator ran → MDM `read`, `estimation_log`
- Billed period/usage and **which upstream checks CC&B skipped** → CC&B `bill`, `bill_calc_log`
- Prior complaints, hold agreements (structured flag or free text), customer's stated date → CRM `ticket`, `note`
- Revenue posted/final, credit note drafted/posted → GL `posting`, `credit_note`
- Known engineering issue to link instead of duplicating → Jira `issue`, `issue_link`

`master_refs` in case state (and the dashboard Summary tab) lists all of these keys for a case with their source and evidence id.
