# Delivery gates

Complete in order. Record evidence and request approval before each next phase. Use synthetic fixtures through development. Phases 7–9 exercise posting contracts in tests only. No real collections before Phase 10 integrity checks, integration approval, security review and deployment authorization. Lending also needs separate legal and owner clearance.

| Phase | Deliverables | Acceptance criteria |
|---|---|---|
| 1. Architecture and schema | Nine root files, domain model, ER diagrams, decisions | Review requirements 1–17, resolve internal references, verify Git exclusions and preserve .github |
| 2. Database setup and migrations | Approved runtime upgrades, isolated dependencies, SQLAlchemy models, Alembic baseline | Verify Python 3.12 and supported patched MySQL subject to the [local-only 8.0.32 exception](MYSQL_LOCAL.md), authenticated least-privilege access, clean migration and restore on disposable database, FK and uniqueness tests |
| 3. Authentication and authorization | Bootstrap, verification, login, recovery, session revocation, grants | Concurrent appointment cannot create third admin, invalid tokens, suspended users and unauthorized changes denied |
| 4. Member management | Approval queue, profiles, sharing controls | Administrators can decide verified registrations, duplicates rejected, all nine configurable fields default to all active verified approved members and revocation takes effect |
| 5. Admin and member dashboards | Responsive navigation, charts, filters and cards | Requirements 8–9 mapped to views, keyboard and mobile checks pass, fixture totals agree and protected data stays hidden |
| 6. Monthly contributions | Effective rates, cycle job, obligations and arrears | Confirm eligibility rules, test midnight IST, replay, partial balances and historical immutability |
| 7. Payment integration | TeamPay adapters, cash entry, receipts, multi-month allocations | Sandbox and manual evidence tests reject forged or duplicate confirmations, overpayment and wrong recipients. Cash and bank remain distinct |
| 8. Expenses | Categorized expenses, private receipt storage, correction requests | Unauthorized downloads and unsafe uploads denied, corrections retain original history |
| 9. Loan and lending management | Requests, polls, approvals, repayment schedules and overdue tracking | Confirm rules before enabling features. Test borrower exclusion, single vote, deadline, two approval gates, liquidity races and split repayments |
| 10. Ledger and reconciliation | Atomic posting, reversals, clearing, deposits and matching | Every journal balances, duplicate commands post once, forced failure rolls back, transfers add no income and unmatched lines are visible |
| 11. Reminders and notifications | Dedicated scheduler, in-app and Brevo deliveries | Test all dates, leap February, missed runs, retries and verified cash or online payments suppressing later reminders |
| 12. Excel register and historical import | Annual register, staging, preview, confirmation and audit | Monthly totals reconcile, duplicates and changed uploads blocked, historical loans and payments preserved |
| 13. Reports and analytics | All 13 reports in requirement 15, PDF and XLSX | Reconcile filtered totals with ledger and obligations, verify privacy at generation and download |
| 14. Security and integration testing | Pytest suite, browser tests, recovery rehearsal and security review | Denial, concurrency, replay and restore checks pass. Resolve release-blocking findings and document residual risks |
| 15. Online deployment | Approved Docker services, Nginx, HTTPS, monitoring, backup and rollback runbooks | Migrate to supported security-patched MySQL and pass target compatibility, restore and rollback checks before production. Owner authorizes release, smoke checks pass, single scheduler verified and unapproved integrations remain off |

## Coordinated historical records and donations gate

Before release, reconcile manual and XLSX entries against the same synthetic ledger, including overlapping opening balances, concurrent retries, reversals, denied reads and exports, and zero historical notifications. Verify January 2027 issuance independently. Check both dashboards and exports against finalized totals.

## Local verification at 0011

Local cutover and regression checks completed. Before release, verify a sanitized real workbook layout, rehearse recovery of the populated target on a separate server and run competing historical confirmation requests. Live lending, background scheduling and external deployment remain disabled.

## Overview and persistent sessions gate

The local 0012 gate includes real browser reopen, aggregate and privacy tests, MySQL procedure denial and responsive chart checks. Production deployment remains a separate approval. Test the production signing-key lifecycle and multi-device renewal before release.

## Member statements gate

Member payment cards, advance details, transaction history and the unified Annual Reports view are implemented locally at revision 0012. Live lending, scheduler activation and deployment remain outside this phase.

## Member tools gate

Member experience updates, private profile defaults, lifetime income summary and dated annual allocations implemented locally. Notification read markers stay in the browser. Live lending, scheduler and public deployment remain disabled.

## Administrator workspace gate

Primary workspace selection, personal-mode enforcement, administrative statements, register downloads, grouped ledger and shared responsive styling implemented locally at 0013. TeamPay processing and lending rules remain unchanged.

## Local prelaunch checkpoint ? v1.0-prelaunch

Member and administrator workspaces are checkpointed for local development at schema revision 0013. The latest regression and responsive checks are recorded in PROGRESS.md. Keep the encrypted database backup separate from the source tag. Public deployment, scheduled reminders and live lending remain gated on separate review and approval.

## Revision 0014 local update

Historical entry, workspace separation and private support are available locally. Live lending, automatic scheduling and public deployment remain gated.

## Pre-deployment QA, 29 December 2026

Pre-deployment audit completed locally. Release is blocked pending isolated Linux build, reviewed least-privilege and definer grants, HTTPS, protected evidence storage, restore and remaining interaction checks. No public deployment or scheduling approval. See QA_REPORT.md.
