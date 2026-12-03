# Security & data-protection review — Utilico dispute reconciliation

Date: 2026-12-01 · Scope: customer portal (FastAPI), staff dashboard (Streamlit), skills/main agent, six source DBs, audit/portal/checkpoint stores.
This is a **technical gap assessment, not legal advice or a compliance certification.** The prototype holds only fictional data today; the assessment is of the design as if real customer data were loaded.

## 1. How it was checked
| Check | Tool / method | Result |
|---|---|---|
| Static code analysis | Bandit 1.9 | 0 high, 0 medium, 4 low |
| Dependency vulnerabilities | pip-audit | No known vulnerabilities |
| Hard-coded secrets | regex scan + review | No API keys. **Demo passwords in source** (F4) |
| Live attack probes (portal) | scripted: authN, IDOR, SQLi, brute force, enumeration, CSRF, headers, cookies, input limits, flooding, logout | see §3 |
| Injection into staff UI | headless Chrome, customer payload (markdown + HTML + script) | tracking pixel confirmed (F6) |
| Data inventory | row counts, file permissions, leak search across audit/checkpoint/log files | see §4 |
| Automated tests (54) | pytest | role enforcement, read-only DBs, login removal, ID sync pass |

Not tested: TLS/infrastructure, real SSO, penetration testing by a third party, load testing, the optional LLM path, Streamlit internals beyond the checks above.

## 2. Scorecard
| Area | Status |
|---|---|
| Authentication on customer API | **Pass** — every data endpoint 401 without a session |
| Customer data isolation (IDOR) | **Pass** — customer B cannot see A's tickets or bill; identity comes from the session, never the request |
| SQL injection | **Pass** — parameterised/fixed queries; injection strings → 401, no 500s |
| Separation of duties (CSR/CSM) | **Pass** — enforced server-side and in the graph; tested |
| Read-only access to source systems | **Pass** — `mode=ro` + `query_only`; writes rejected by tests (see F10) |
| Customer login removal | **Pass** — open sessions die on the next request |
| Dependencies | **Pass** — no known CVEs |
| Transport security | **Fail** — plain HTTP on all interfaces |
| Brute-force / abuse protection | **Fail** — none |
| Input validation / size limits | **Fail** — none |
| Credential handling | **Fail (demo-grade)** |
| Data at rest | **Fail** — unencrypted, world-readable |
| Data minimisation & retention | **Fail / design gap** — see §4 |
| Web hardening (headers, docs, session lifetime) | **Partial** |

## 3. Findings
Severity is for a production deployment with real data. "Confirmed" = reproduced against the running apps.

| ID | Sev | Finding | Evidence | Fix |
|---|---|---|---|---|
| F1 | High | **No TLS.** Both apps serve plain HTTP and listen on `*` (all interfaces); no HSTS. Passwords, session cookies and personal data cross the network in clear text. | Confirmed: sockets `*:8000`, `*:8501`; no `Strict-Transport-Security`; cookie lacks `Secure`. | Terminate TLS at a reverse proxy/ingress, bind apps to localhost/private network, set HSTS and `Secure` cookies. |
| F2 | High | **No rate limiting or lockout.** 40 wrong passwords → all 401, no throttle; correct password still worked. 12 tickets in 0.1 s all accepted, and **each launches a case**. Staff login has no lockout either (code). | Confirmed. | Per-IP/per-account throttling and backoff, lockout + alert, ticket quotas, queue the case start. |
| F3 | High | **No input limits.** A 1.5 MB ticket description and a 5,000-char category were accepted. The text is then copied into the CRM fact, the case state and every checkpoint → storage/DoS and data bloat. | Confirmed; `portal.db` 3 MB, `checkpoints.db` 19 MB after ~18 cases. | Length caps (e.g. 2,000 chars), body-size limit at the proxy, reject control characters. |
| F4 | High | **Credentials.** Plain-text demo passwords sit in `auth.py` and the README. All customers share one password hash; the PBKDF2 salt is one static constant; 100k iterations (current OWASP guidance ≈ 600k for PBKDF2-SHA256). | Confirmed: 15 customers → 1 distinct hash. | Per-user random salt, Argon2id/scrypt or ≥600k PBKDF2, no passwords in source/docs, SSO/OIDC with MFA for staff, forced reset on first login. |
| F5 | High | **Personal data unencrypted and world-readable.** Every `.db` is mode 644; the checkpoint store holds a full copy of each case's evidence including free text. | Confirmed (`ls -l`; customer text found in `checkpoints.db`). | Encrypted volume + field-level encryption for free text/phone, 600 permissions, dedicated service user, backups encrypted. |
| F6 | Med | **Customer-controlled markdown rendered in the staff UI.** A customer's `![x](https://…/pixel.png)` made the staff browser request the attacker's URL (tracking pixel: leaks staff IP/timing); links render. Raw `<script>`/`onerror` did **not** execute (Streamlit escapes HTML). | Confirmed in Chrome. Affects the queue snippet, Customer-ticket tab and chat transcript. | Render customer text with `st.text`/escaped code blocks, never markdown; strip URLs; set a CSP restricting `img-src`. |
| F7 | Med | **Sessions never expire.** Portal sessions are in memory with no TTL and no idle timeout; cookie has no `Max-Age`; server restart drops all sessions. | Confirmed (cookie flags; code). | Idle + absolute timeouts, server-side session store, rotate id on login. |
| F8 | Med | **No security headers.** Missing CSP, `X-Frame-Options`/frame-ancestors (clickjacking), `X-Content-Type-Options`, `Referrer-Policy`. | Confirmed. | Add via middleware / proxy. |
| F9 | Med | **API docs public.** `/docs`, `/redoc`, `/openapi.json` return 200 without login (schema disclosure). | Confirmed. | Disable in production. |
| F10 | Med | **Read-only guard uses `assert`** (`tools/db.py`, Bandit B101): removed under `python -O`. The OS-level `mode=ro` open still blocks writes, so this is defence-in-depth, not an open hole. | Bandit; tests confirm writes fail. | Replace with an explicit `raise`. |
| F11 | Med | **No need-to-know controls.** Any CSR/CSM sees every case and all fields (notes, phone, transcripts); no assignment, masking or access logging of views. No MFA on staff login. | Code review. | Case assignment, role-based field masking, log reads of personal data, MFA. |
| F12 | Low | Login timing differs (existing 15 ms vs unknown 7 ms) → account enumeration by timing. Messages are identical. | Confirmed. | Always run the hash, constant-time path. |
| F13 | Low | Three silent `except: pass/continue` blocks (Bandit B110/B112): failures vanish without logging. | Bandit. | Log and count. |
| F14 | Low | Audit log is append-only via triggers, but anyone with file write access can drop them; no hash chain / WORM. | Code review. | Hash-chained entries or write-once storage, separate DB identity. |
| F15 | Low | App logs hold client IPs (121 of 124 lines): personal data with no retention rule. | Confirmed. | Retention + access control for logs. |

## 4. "We are handling too much data" — data-minimisation assessment
**What is processed per case (fictional now):** account/meter ids, bill and amounts, **every daily meter read for the month** (30 rows per customer — granular usage can reveal occupancy/lifestyle), work orders and technician notes, CRM tickets and notes, the customer's chat transcript and phone number, staff names/ids.

| Issue | Evidence | Recommendation |
|---|---|---|
| **Whole-month reads fetched for every case**, though the decision only needs reads after the disconnect date and the totals. | `get_reads` pulls 1–30 Nov | Fetch only the window needed; store totals + record ids, not every row. |
| **Evidence duplicated everywhere:** case state, checkpoints (one copy per graph step), audit details, dashboards. `checkpoints.db` = 19 MB for ~18 cases (inflated by the test payload, but the mechanism is real). | Confirmed | Persist references (record ids/hashes) not copies; purge checkpoints when a case closes. |
| **Free text kept whole:** CRM notes, technician notes, chat transcripts are stored and displayed in full. | Confirmed | Redact identifiers, cap length, retain transcripts for a fixed period. |
| **No retention or deletion anywhere.** Removing a customer login keeps all data; there is no export or erase path. | Code review | Retention schedule per store; pseudonymise audit entries rather than delete (keeps accountability). |
| **Everyone sees everything** (F11). | Code review | Show CSRs masked fields (phone, notes) unless needed. |
| **Optional LLM** sends customer/CRM text to an external provider if `ANTHROPIC_API_KEY` is set. Off by default. | Code | Needs a data-processing agreement, identifier masking and DPIA first. |
| Customer-id/meter-id appear in every audit/log line (needed for traceability). | Confirmed | Keep, but pseudonymise in exported logs. |

## 5. UK GDPR / GDPR mapping (gap view)
| Requirement | Status |
|---|---|
| Art. 5(1)(c) data minimisation | **Gap** — §4 |
| Art. 5(1)(e) storage limitation | **Gap** — no retention/deletion |
| Art. 5(1)(f) / Art. 32 integrity & confidentiality | **Gap** — F1, F4, F5, F7, F8 |
| Art. 25 data protection by design/default | **Partial** — read-only sources, role separation, isolation are good; defaults over-collect |
| Art. 22 automated decisions | **Supported** — recommendations need CSR validation and CSM approval; guard against rubber-stamping |
| Art. 15–17 access / rectification / erasure | **Gap** — no export or erase workflow |
| Art. 30 records of processing, Art. 35 DPIA | **Not done** — a DPIA is likely required (large-scale, profiling-adjacent) |
| Art. 28 processors (LLM, hosting) | **Not done** |
| Art. 33 breach detection/notification | **Gap** — no monitoring or alerting |
| Accountability / audit trail | **Partial** — good trail (F14) |

## 6. Remediation plan
**Before any real data (P0):** F1 TLS · F4 credentials (SSO/MFA, real hashing) · F5 encryption + permissions · F2 throttling/lockout · F3 input limits · retention + deletion policy · DPIA.
**Before pilot (P1):** F6 escape customer text · F7 session lifetime · F8 headers · F9 disable docs · F10 raise instead of assert · F11 case assignment/masking/view logging · minimise reads and checkpoint copies.
**Hardening (P2):** F12–F15, hash-chained audit, log retention, third-party penetration test, dependency scanning in CI (pip-audit + Bandit already run clean).

## 7. What is already good
Every customer endpoint requires a session; no cross-customer access; no SQL injection; strict role separation with server-side enforcement (and tests); source systems are read-only at the OS level; HttpOnly + SameSite cookies; JSON-only API rejects `text/plain` (CSRF mitigation); customer-supplied HTML/script is escaped; open sessions end when a customer login is removed; no known dependency CVEs; no API keys in code.
