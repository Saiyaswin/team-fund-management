# TeamFund architecture

## Runtime

One modular monolith shares domain services and a MySQL schema. Deploy the FastAPI web process and a single dedicated APScheduler process from the same versioned Docker image. No scheduled jobs start in web workers.

```mermaid
flowchart LR
  Browser -->|HTTPS| Nginx --> Web[FastAPI]
  Web --> Services[Application services]
  Scheduler[APScheduler] --> Services
  Services --> DB[(MySQL)]
  Services --> Private[Private files]
  Services --> Adapters[TeamPay and Brevo adapters]
  Provider -->|Signed events| Nginx
```

Jinja2 renders HTML5 with Bootstrap 5, CSS and progressively enhanced JavaScript. Chart.js receives authorized summaries with matching accessible tables. Use a collapsible sidebar, keyboard navigation, labeled inputs, visible focus, text status alongside color and scrollable registers. Provide loading, empty, validation, denied and retry states. Test mobile and desktop layouts. Separate admin and member navigation follows requirements 8 and 9.

## Proposed layout

```text
app/
  main.py
  core/                 configuration, security, time, money
  db/                   engine, metadata, transaction scope
  modules/
    identity/  members/  contributions/  teampay/
    ledger/    expenses/ loans/          voting/
    notifications/       imports/        reports/  audit/
  adapters/             bank, gateway, QR, Brevo, storage
  jobs/                 scheduler entry point and handlers
  templates/            layouts, member, admin, emails
  static/               css, js, vendor
migrations/             Alembic revisions
tests/                  unit, integration, concurrency, browser
deploy/                 Docker and Nginx
```

Each module owns routes, Pydantic contracts, policies, services, SQLAlchemy 2 models and repositories. Routes call services. Services use public module interfaces and one transaction per command. Repositories do not commit independently. Use PyMySQL in synchronous handlers. Keep external network calls outside locked transactions. Only ledger writes journal lines. Audit records and notification intents commit with domain changes.

## API contracts and ownership

Phase 2 exposes only public operational probes outside the business API. GET /health checks the web process. GET /ready checks an authenticated database connection and returns a generic 503 when unavailable. Swagger and OpenAPI are available in development and test.

Browser pages and versioned JSON routes share authorization and query projections. Paths below are relative to `/api/v1`. Braces denote resource IDs. All endpoints require an active session except registration, verification, login, recovery and independently authenticated webhooks.

| Module | Representative operations | Boundary |
|---|---|---|
| Identity | POST /auth/register, /auth/verify, /auth/login, /auth/refresh, /auth/logout, /auth/forgot, /auth/reset | Rate limited, generic recovery responses |
| Members | GET /me, /members/{id}, PATCH /me/privacy, POST /members/{id}/decision, /members/{id}/suspend | Self, explicit sharing or authorized duty |
| Administration | POST /api/v1/admin/{uid}/{action} | Primary controls appointment and grants, check specific authority for settings |
| Contributions | GET /obligations, /cycles, POST /rates | Self or authorized staff, future rates only |
| TeamPay | POST /payments, /payments/manual, /payments/{id}/verify, /webhooks/{provider}, GET /payments/{id} | Owner initiates, verifier confirms, adapter authenticates events |
| Ledger | GET /ledger, POST /deposits, /settlements, /matches, /journals/{id}/reverse | Financial permissions and reason for corrections |
| Expenses | POST /expenses, GET /expenses/{id}/receipt | Authorized staff and private attachment checks |
| Loans and voting | POST /loan-requests, /polls/{id}/votes, /loan-requests/{id}/decision, /loans/{id}/disburse, /loans/{id}/repayments | Borrower, eligible voter or authorized officer by action |
| Notifications | GET /notifications, POST /notifications/{id}/read | Recipient only |
| Imports | POST /imports, GET /imports/{id}/preview, POST /imports/{id}/confirm | Import permission and unchanged digest |
| Reports and audit | GET /overview, /register, /audit, POST /reports, GET /reports/{id}/download | Scoped projections, audit permission, renewed export checks |

Use integer amount_paise with INR, ISO dates and UTC timestamps. Validate bounded page sizes, cursor, year, date range, method and allowlisted sorts. Reject unknown write fields. Return 201 for creation, 202 for queued work, 401 for missing identity, 403 for denied actions, 404 for hidden resources, 409 for conflicting state, 422 for invalid input and 429 for throttling. Errors expose a stable code, safe message and request ID.

Require Idempotency-Key on user financial commands. Namespace by actor and action, bind to canonical request content and compare against the stored request digest on retries. Return the prior result for identical requests and reject changed payloads. Provider event uniqueness is independent of client keys. Never send monetary values through JavaScript floating-point calculations. Use server totals and decimal strings or BigInt for display.

## Workflows

1. **Identity.** An offline restricted command prompts privately for the first administrator credential, verifies ownership and atomically claims slot 1. No public bootstrap route. Hash passwords using Argon2id. Send a single-use six-digit OTP through Brevo over verified HTTPS. Bind its keyed digest to the account, purpose and five-minute expiry. Allow five incorrect attempts and require 60 seconds between sends. Verification moves the account to pending administrator approval. Registration has no member quota. The estimate of 15 is for planning only. All administrators may review verified registrations, verify payments and manage sandbox loan decisions, disbursements and repayment verification. Either primary controls rates, receiver settings, appointments and grants. Serialize appointments on the original primary user before authenticating the actor and lock the current seat list for a shared read. Unique seat and member keys plus a range check cap administration at two primaries and six additional administrators. Issue short-lived signed JWTs in Secure, HttpOnly, SameSite cookies with issuer, audience, algorithm and expiry checks. Rotate refresh tokens and check session revocation, current grants and active status on each request. Revoke on logout, suspension, password reset or role change.
2. **Privacy.** Filter rows and fields before serialization, HTML rendering, chart aggregation and export. Only owners can change their own sharing rules. Default only the nine configurable fields to all active, verified, approved members when no field rule exists. Keep other fields private. For each field allow selected active approved members or all active approved members. Apply revocation immediately, including cached exports. Check administrative access separately against the authorized duty. Recheck grants on download and invalidate stale artifacts. Avoid small-group filters that expose individual records. Never include hidden data in page source.
3. **Cycles.** At 00:00 Asia/Kolkata on the first day of each month, claim the month, freeze rate and eligible members and issue obligations atomically. Start at 20000 paise per eligible member. Do not issue live obligations until administrator and new-member eligibility are confirmed. Reconcile missed runs in order from historical eligibility evidence. Stop for review if evidence is incomplete. Derive annual targets from cycle data.
4. **TeamPay.** Resolve the verified account, validate selected open amounts and create a pending request. Adapter capabilities cover QR/intent creation, status lookup, webhook authentication and settlement retrieval. Direct UPI QR and intent are instructions only. Keep unavailable capabilities disabled. Verify raw webhook signature and freshness, deduplicate event, check authorized status, INR amount, recipient and reference. On timeout keep pending and reconcile. Without API authority, require staff comparison to actual bank records. Never trust screenshots, callbacks or submitted UTRs.
5. **Cash and posting.** Capture requirement 7 fields, recorder and verifier. Lock and revalidate balances, post receipt and journal, allocate months and queue confirmation together. A cash deposit moves cash to bank. Gateway settlements clear receivables and split fees. Match statement lines and investigate exceptions. Apply [posting constraints](DATABASE_SCHEMA.md) to expenses, refunds and reversals. Keep real posting disabled until the ledger gate passes.
6. **Voting.** Snapshot voters, limited disclosure, deadline and threshold. Notify eligible members and admins. Exclude borrower, lock vote and close operations, require passing result plus admin authorization, then check liquidity under lock. Split repayments into principal and interest. Keep lending disabled pending owner and compliance clearance.
7. **Reminders.** At the administrator-configured Asia/Kolkata time (proposed 09:00), run on 1, 5, 10, 15, 20, 25 and 30, skipping nonexistent dates. Deduplicate by recipient, obligation, day and channel. Recheck remaining balance immediately before each in-app or Brevo delivery and retry. Cancel queued reminders for each cleared month in the verification transaction, including manual CASH. Pending claims do not reduce the balance. Continue reminders for partial payments and other unpaid months. A message already handed to Brevo cannot be recalled. Use bounded backoff, delivery history and manual review for uncertain Brevo outcomes.
8. **Files.** Quarantine uploads outside web root. Limit bytes, expanded size and rows, inspect signatures and MIME, reject executable content, macros and formulas, scan before access. Use random storage keys. Stage OpenPyXL rows, preview validation and duplicates, confirm digest and post through ordinary services. Escape spreadsheet formula prefixes on export. Generate scoped PDF with ReportLab and XLSX with OpenPyXL. Expire artifacts.

## Operations

For the temporary [local MySQL exception](MYSQL_LOCAL.md), isolate development and disposable tests with separate schemas, credentials and connection pools. Validate the expected endpoint, effective account and schema before writes. Set UTC and verify strict mode per session. Shared service administrators retain access and workloads share resources. Production requires a supported, security-patched MySQL target and a rehearsed migration and restore.

Terminate HTTPS at Nginx, restrict trusted proxy headers, enforce CSRF tokens and origin checks on cookie writes, use CSP, Jinja autoescaping and parameterized queries. Apply shared throttling at ingress and identity checks in the app. Separate runtime, migration and backup privileges. Inject secrets at runtime. Encrypt sensitive fields and backups with separately controlled keys. Log request IDs and redacted outcomes. Monitor missed cycles, failed deliveries, unmatched bank lines and posting errors. Plan encrypted off-host backups, binary log recovery and isolated restore drills with balance reconciliation. Agree retention and recovery objectives before deployment.

## Local loan sandbox

New agreements snapshot a seven-day minimum. For each principal portion retired before day seven, add that portion times the remaining days to the first period's cumulative principal-days. The remaining principal accrues normally. Store extra days and the rounded adjustment on the verified receipt. Agreements without this term receive no adjustment. Recompute at approval against the independently entered statement date and reject mismatches.

Confirmed anniversary convention for new sandbox agreements only. Anchor each period to the original IST disbursement day, clamped to the last valid day without drifting the subsequent anchor. Divide each outstanding principal segment's elapsed IST days by the actual number of days in its anniversary period. Include the funding day and exclude the repayment day. Sum unrounded principal-day amounts for the period, multiply by the agreed monthly rate, then round half-up to integer paise. Subtract previously recognized charges so a partial payment cannot trigger repeated rounding. At maturity any stub is due, without changing the principal deadline. Overdue principal continues at simple interest without penalty. Unpaid interest stays separate and never earns interest. Existing agreements retain their original calculation and allocation methods.

The decision transaction records the approval method in audit_events alongside the loan decision and in-app notices. The administrator ID and timestamp come from the authenticated session and server clock. The administrator name snapshot is encrypted and shown with the reason only in administrator review. The original voting deadline and ballots remain intact. Early release requires a matching direct approval audit event.

Only the local profile attaches a serialized SQLite workspace under %LOCALAPPDATA%\TeamFund\loan-sandbox.sqlite3. It reuses the mapped models and authenticated IDs, current administrator roles, configured monthly rate and encrypted TeamPay receiver. Member identities use synthetic placeholders. Simulated votes, notices, audits, evidence, receipts and balanced journals stay separate from MySQL and production reports. Use one local server process. The shared rate setting remains primary-only. No live payout integration exists.

## Cash reconciliation

Serialize claims, decisions, direct receipts and internal deposits on the fund lock. Reserve pending months without posting. Only verified receipts create balances. Deduct allocations from each original advance lot for both register formats. A deposit references the pinned TeamPay receiver and requires independent confirmation of the linked account credit. It moves cash to bank without changing reserves or free funds. No bank connection is used.
