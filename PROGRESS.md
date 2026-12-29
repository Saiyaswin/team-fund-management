# TeamFund progress

## 2026-12-24 · Phase 1

Architecture and database design documented. At the Phase 1 handoff, owner review was pending. No Phase 2 implementation, installation, database login, migration, payment, deployment, commit or push performed.

## Environment baseline

- Confirmed project root team-fund-management and Git main with no initial commits. Existing .github contains five modernize runtime files.
- Direct .venv interpreter worked in isolation with Python 3.10.4 64-bit and pip 22.0.4. Shell initially resolved global Python. Only pip and setuptools 58.1.0 were installed. pip check found no broken dependencies.
- MySQL80 was running. TCP 127.0.0.1 port 3306 returned MySQL 8.0.32 handshake. Authentication, schema access and privileges untested.
- No application dependencies or frontend assets configured. See REQUIREMENTS.md for the planned stack.

## Pre-commit design review

Reviewed all 51 proposed tables, administrator authority, reminder cancellation, privacy, posting and retry rules. The schema now identifies conditional tables. Phase 2 should plan incremental migrations following dependencies. Runtime enforcement, concurrency and delivery behavior still require implementation tests. The global Git ignore warning occurred only in the restricted shell. No global settings changed.

## Decision register

| Owner decision | Work gated until resolved |
|---|---|
| Do administrators contribute? | Eligibility and targets in Phase 6 |
| Does a newly approved member owe the current month or start next month? | First obligation and cycle catch-up |
| Which receiving account and authorized verification provider will be used? | Live TeamPay configuration and reconciliation |
| May outside borrowers apply? | Borrower identities and repayment workflow |
| What voting threshold, denominator and deadline apply? | Poll closure and approval |
| Which interest method, rate basis and rounding rules apply? | Charges and repayment calculations |
| Which Indian legal, regulatory and banking requirements apply? | Compliance review and authorization before live lending |

## 2026-12-24 - Phase 2

- Step 2.1 complete. Owner selected the VS Code interpreter. Verified isolated Windows x64 CPython 3.12.16 in `.venv-312`, system site packages disabled, initially only pip 26.3.1. Started clean on main at 9bbe047.
- Step 2.2 complete. Installed stable PyPI wheels with SHA-256 verification. All 39 installed dependencies match the two files exactly. Only pip is additional.
- Runtime including transitives - alembic==1.20.1, cryptography==51.0.1, fastapi==0.168.4, jinja2==3.1.6, pydantic==2.14.4, pydantic-settings==2.16.4, pymysql==1.2.4, python-dotenv==1.2.4, python-multipart==0.0.37, sqlalchemy==2.1.10, uvicorn[standard]==0.58.0, annotated-doc==0.0.7, annotated-types==0.8.0, anyio==4.16.0, cffi==2.1.1, click==8.5.1, h11==0.16.0, httptools==0.9.0, idna==3.22, mako==1.4.3, markupsafe==3.0.4, opentelemetry-api==1.46.2, pycparser==3.12, pydantic-core==2.50.5, pyyaml==6.0.5, starlette==1.11.2, typing-extensions==4.16.0, typing-inspection==0.4.5, watchfiles==1.3.0, websockets==17.4.
- Development additions - httpx==0.29.0, pytest==9.2.0, certifi==2026.11.20, colorama==0.4.6, httpcore==1.0.9, iniconfig==2.3.1, packaging==26.4, pluggy==1.7.0, pygments==2.21.1.
- All direct imports passed. Verified offline Alembic migration context with SQLAlchemy's MySQL/PyMySQL dialect, PyMySQL cryptography support, typed Pydantic settings and Jinja2 rendering. pip check returned `No broken requirements found.`
- In-memory FastAPI TestClient GET /health returned HTTP 200 and `{"status":"ok"}`. Temporary pytest test passed and was removed. Starlette deprecated TestClient support for httpx and recommended httpx2. Review before future upgrades. No substitution made.
- PyPI release metadata showed no active advisories or yanked wheels for the 39 pins on the check date. This excludes pip, OS components and independent analysis of bundled libraries. Recheck before release.
- Restricted network access and report decoding were resolved using approved PyPI access and UTF-8. Git's global ignore warning recurred. No remaining installation blocker. No persistent service, database connection or migration tested.

## Step 2.3 - revised local plan

Step 2.2 accepted. The owner chose existing MySQL80 (8.0.32 at 127.0.0.1 port 3306) to conserve memory and simplify local development. This supersedes the separate 8.4 installation proposal. See [Workbench plan and SQL](MYSQL_LOCAL.md). No production exception.

Verified running service, listener and 8.0.32 server binary. pip check passed. SQLAlchemy 2.1.10 and Alembic 1.20.1 compiled representative MySQL DDL and locking SQL offline with PyMySQL 1.2.4 and cryptography support. No login, SQL execution, grant validation, migration or restore occurred. TLS, effective isolation, live server settings and full schema behavior remain unverified.

## Step 2.3B - 2026-12-24 preflight

**Blocked on endpoint identity.** Owner-reported Workbench metadata from MySQL80 at 127.0.0.1:3306 confirmed 8.0.32, root@localhost, partial_revokes=0, mandatory_roles empty, read_only=0, generated_random_password_length=20 and zero schema and account name conflicts. SQL mode was `ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION`. TLSv1.2 and TLSv1.3 supported, negotiated cipher TLS_AES_128_GCM_SHA256, require_secure_transport=OFF. Encryption alone does not prove identity.

Read-only public certificate inspection in `C:\ProgramData\MySQL\MySQL Server 8.0\Data\` confirmed both files. Both are valid from 2026-07-28 03:40:31 UTC through 2036-07-25 03:40:31 UTC. Both have 2048-bit public keys, SHA-256 signatures and no Subject Alternative Names. Both issuers are the CA subject below. Verified CA self-signature, CA basic constraints, matching leaf issuer and direct leaf signature against the CA.

| File | Subject CN | SHA-256 certificate fingerprint |
|---|---|---|
| ca.pem | MySQL_Server_8.0.32_Auto_Generated_CA_Certificate | `9f96e999f50b9175553b5526bad3dd0812518ae75ff1c2b80e9cc374e1f6ab07` |
| server-cert.pem | MySQL_Server_8.0.32_Auto_Generated_Server_Certificate | `77f471c5aefb47a4b484ed4497a71574c774265616565684a5fcde7635ded694` |

Neither 127.0.0.1 nor localhost matches the leaf. No live peer certificate was checked. No private keys, database records or credentials were accessed by the assessment. No grants or provisioning executed. See [the provisioning hold and permission review](MYSQL_LOCAL.md). No shared-server changes authorized.

## Step 2.3B.1 - 2026-12-24 live TLS verification

OpenSSL 3.5.9 used MySQL STARTTLS at 127.0.0.1:3306 without login or SQL. Verified the independently read public CA fingerprint against Step 2.3B and used it as the only trust anchor. All three handshakes presented the exact recorded server SHA-256 fingerprint. The chain diagnostic passed (code 0, TLS 1.3, TLS_AES_256_GCM_SHA384). Strict IP verification failed with code 64 and strict localhost DNS verification failed with code 62. The temporary public CA copy was removed after the diagnostics.

MySQL80 was running. PID 7408 listened on 0.0.0.0 and [::] on ports 3306 and 33060. Remote reachability was not tested. No configuration, firewall, credentials, grants or certificates changed. No exception activated.

The [revised review procedure](MYSQL_LOCAL.md) proposes mandatory TLS with a dedicated CA and a narrowly restricted local-only name-check exception. Production requires strict identity verification. Separate privileged session approval is required. Test DML is table-specific only. Proposed teamfund_test_migrator needs approval and a new conflict check. No account or schema created.

## Step 2.3B.2 - 2026-12-24 network and provisioning preparation

Owner approved the four-account design and the [local-only TLS policy](MYSQL_LOCAL.md). No activation or provisioning. Restrict the exception to explicitly approved local development and synthetic tests on 127.0.0.1:3306 with verified dedicated CA, mandatory TLS and REQUIRE SSL. No plaintext, CERT_NONE or weaker retries. Another certificate from that CA could impersonate the endpoint if the connection is redirected. Production, staging, remote environments and CI must reject the exception. Production requires strict endpoint identity and supported security-patched MySQL.

Windows Firewall service running. Domain, Private and Public enabled, default inbound block. Interface 15 was Public with IPv4 Internet and IPv6 NoTraffic. MySQL80 listens on IPv4/IPv6 wildcard addresses on TCP 3306 and 33060. Enabled inbound Port 3306 and Port 33060 rules allow any remote address across all profiles and interfaces, including Public. Separate Public mysqld TCP/UDP rules target XAMPP. No applicable MySQL80-specific block identified. Other devices may connect if routing permits. No external probe, router or NAT check. No firewall or server changes.

Copied only the verified public CA to `C:\Program Files\TeamFund\Trust\mysql80-ca.pem`. Source and destination match the Step 2.3B SHA-256 fingerprint. OpenSSL confirmed the destination and unelevated Python loaded exactly one CA offline. Standard users have read/execute access. No private keys or Git trust files. No repeat handshake.

Prepared ordered SQL for two empty schemas and four locked identities. Each migrator initially gets CREATE only for its schema. App and pytest receive no table rights until reviewed objects exist. No SQL executed. Backup availability, updated four-name conflict check, grants, authentication, isolation, migration and recovery remain unverified.

Backup evidence check found no recognizable MySQL dump/backup scheduled task or backup directory at the MySQL Server 8.0 Backups, ProgramData TeamFund Backups or C drive WindowsImageBackup locations. This limited metadata check cannot rule out manual, custom or off-host backups. No backup files opened. Require current backup and restore evidence before writes.

## Phase 2 application implementation

Owner authorized offline implementation and local startup independently of provisioning. FastAPI, process settings, SQLAlchemy/PyMySQL connection checks, UTC conversion, five models and Alembic 0001 implemented. Both SQL directions rendered offline. Public CA loaded in a deferred driver check with TLS required. Local TLS exception implemented but inactive. Payments and lending disabled. No MySQL connection, schema change or live migration.

31 offline tests passed with the existing Starlette httpx deprecation warning. Local HTTP checks confirmed /health, Swagger HTML and OpenAPI returned 200 and /ready returned the expected 503. Browser automation was unavailable for visual confirmation.

## Phase 2 completed locally - 2026-12-24

Owner confirmed laptop-only use. Saved the two original rules at `C:\Program Files\TeamFund\Rollback\mysql-inbound-before.json`. Disabled only Port 3306 and Port 33060. Verified ActiveStore state, all profiles enabled with default inbound block, no other matching MySQL80 inbound allow, and loopback TLS 1.3 with approved fingerprint. No external probe or change to the shared listener.

MySQL 8.0.32 mysqldump completed before provisioning with all databases, routines, triggers, events and MySQL grant tables. The protected local artifact `%LOCALAPPDATA%\TeamFund\Backups\mysql80-20261224T154957586672Z.tfbackup` is 6,460,875 bytes. SHA-256 `31e835e08a3f0891b83ed2c5622bba89ee2f3c44a633cc66b58e33f2ee7a9ac9`. Verified encrypted read-back, source stream digest and dump markers. No backup restore performed. Single-transaction consistency covers transactional tables.

Fresh preflight passed. Created two schemas and four loopback-only caching_sha2_password accounts with REQUIRE SSL. Credentials stored as Windows DPAPI ciphertext in ignored role profiles. Alembic ensure_version returned 1142 under CREATE-only rights. Checked for existing tables, bootstrapped the exact empty version table using each schema's migrator, granted table-level tracking access and temporary DDL. Test upgrade, empty-schema downgrade, re-upgrade and live permission and constraint checks passed before development upgrade. Both at 0001. Temporary DDL revoked and migration accounts locked. Application can read settings.id only. Test account has SELECT and INSERT on users and INSERT on admin_slots only.

46 tests passed including 31 original and 5 live MySQL tests. Existing Starlette httpx warning. Verified UTC, TLS 1.3, role and schema isolation, unique, FK and slot enforcement, fixture rollback, and HTTP 200 on /health, /ready, /docs and /openapi.json. The local exception is active only in the approved profiles. No payments or lending.

Phase 2 approved and committed locally as 45e83de. The staged inspection covered 35 files. The credential-loader match was a function call, not a stored password. Clean working tree confirmed before Phase 3. Nothing pushed.

## Phase 3 - authentication and authorization

Implemented registration with optional private profile data, normalized contacts, Argon2id, single-use verification and reset codes, encrypted local inbox, optional SMTP, session rotation and revocation, CSRF, throttling and administrator workflows. Secondary suspension/reinstatement rights require a primary grant. No initial development administrator was created. Follow the [private bootstrap instructions](DEVELOPMENT.md#first-administrator-and-local-mail).

Migrated teamfund_test from 0001 to 0002 first. Tested live signup, verification, FK, unique and check constraints, DB isolation and denied direct slot writes. Two simultaneous secondary appointment requests returned one 200 and one 409. Grant and revocation passed and the temporary synthetic identities were removed. Migrated teamfund_dev afterward. Both migration accounts relocked. No other databases modified. The restricted view uses the locked migrator as its definer.

63 pytest checks passed including 7 live MySQL checks. The pre-existing Starlette httpx deprecation warning remains. The baseline SQL check now targets 0001 explicitly, and the slot constraint check uses the restricted view. Additional checks covered the race on MySQL and a DPAPI local mail round trip. SMTP was mocked, no external delivery. Public pages, CSS, JavaScript, /docs, /openapi.json, /health and /ready returned 200 from the local server. Anonymous /admin and /member redirected to login. Tested forms through TestClient. Visual browser checks were blocked by unavailable browser and desktop automation.

Await owner review. No Phase 3 commit or Phase 4 work. Production still requires a supported patched MySQL deployment, strict TLS, independent restore testing and production security controls.

## 2026-12-25 · Phases 4–6

Owner approved Phase 3. Reviewed staged paths, ignored credential files and whitespace, committed db2560b locally and confirmed clean main before starting the combined batch. No push.

Implemented authenticated member directory, profiles, nine sharing categories, immediate revocation, duty-scoped administration, themed dashboards, Chart.js, notices, history, register, scoped rate delegation, combined TeamPay previews and the dedicated monthly job. Revision 0003 is additive. Runtime cannot post payments. No payment or lending integration enabled. Initial ₹200 policy remains inactive awaiting explicit administrator inclusion, joining month and future start approval. Scheduler not launched.

65 offline tests passed including privacy, denial paths, effective rates, IST rollover, approval timing, replay, split allocations, register isolation and migration SQL in both directions. Node syntax checks passed. The existing Starlette TestClient deprecation warning remains. Browser host and native pipe unavailable, so responsive layouts are unverified visually.

Revision 0003 applied to teamfund_test first. All 76 tests passed including 11 live MySQL tests. Applied to teamfund_dev afterward in the same authenticated session. Verified scoped reads and both migration accounts relocked. Restarted the loopback server and verified HTTP 200 on /health, /ready, /docs and /openapi.json with the obligations endpoint present. Phase 7 has not started.


## 2026-12-25 · Phases 7–10 sandbox

Implemented multi-month orders, non-routable UPI test QR, operator-verified synthetic cash and statement credits, gateway simulation, signed allocations, TF receipts, refunds, expenses and private text receipts, corrections, notices, loan simulation, voting, repayments, ledger, deposits, settlement fees and bank matching. Primary-only financial operations. No real payments or live loans. No owner lending policy activated. The sandbox is deliberately limited to manual simulation, one bank destination, one-to-one statement matching and text receipts. No external provider or arbitrary upload handling.

One private session verified the backup and pinned TLS, applied revision 0004 to teamfund_test, ran 87 tests before upgrading teamfund_dev and verified both migration accounts relocked. Final suite after additional checks passed 89 tests, including 15 live MySQL tests. Previous Starlette warning remains. Checked rollback, immutable rows, overspend contention (SQLite), duplicate receipts, forged claims, privacy, partial refunds, corrections, loan gates and split repayments. Checked JavaScript syntax and QR generation. Restarted the server, verified HTTP 200 for health, readiness, docs and schema plus login redirects on all five finance routes. No visual browser check. Phase 11 has not started.


## 2026-12-25 · Phases 11–14

Added administrator-approved reminder schedules, dedicated delivery worker, protected local mail and optional SMTP, in-app history, bounded retry and duplicate controls. Added Excel register, encrypted historical XLSX preview and confirmation, duplicate keys, 13 scoped PDF/XLSX reports and filtered analytics. Archive records are separate from current postings. Live payments, lending and unapproved policies remain off. The scheduler was not started.

One authenticated operator session verified backup integrity and applied 0005 to teamfund_test first. All 102 tests passed including 17 live MySQL checks. Upgraded teamfund_dev afterward and verified both migrators locked. Checks covered payment suppression, retries, archive privacy, authorization changes, report formats, ledger totals, rollback and synthetic SQLite recovery. Node syntax and pip check passed. Restarted the server and verified health, readiness, API schema, docs and protected redirects. No new dependencies. The existing Starlette deprecation warning remains.

Browser and desktop hosts were unavailable. No visual verification, external mail delivery or full MySQL restore was performed. Keep the system local and synthetic. Production still requires an isolated MySQL recovery rehearsal, patched infrastructure, strict TLS identity, approved policies and release review.


## Phase 15 · deployment preparation only

Added a digest-pinned Linux image and Compose topology, a separate strict MySQL 8.4.13.1 profile, Nginx HTTPS on loopback, secret-file configuration, migration and bootstrap commands, dedicated APScheduler service with a database lease, least-privilege grant template, encrypted backup and isolated recovery scripts. See [operator instructions](deploy/README.md). No public deployment, purchase, production account, live transaction or activation.

All 110 tests passed including 17 existing live MySQL80 tests. Deployment tests use mock sessions for production readiness and TLS policy. Checked Compose YAML structure, Bash syntax, pip check and all 38 hashed Linux wheels including dependency metadata. Existing Starlette deprecation warning remains. Docker and Nginx unavailable. Container startup, Compose CLI validation, 8.4 compatibility, certificate handshake, scheduler failover, backup, restore, rollback and target smoke checks remain release gates. No production credentials or certificates generated.


## Gmail verification upgrade (superseded by Brevo)

The previous local launcher used the encrypted Gmail sender profile and a separate DPAPI-protected OTP key. The development inbox requires explicit --local-inbox on the launcher. Numeric email verification uses a five-minute lifetime, 60-second cooldown, single-use account-bound HMAC digests, durable five-failure invalidation and account throttling. Authentication failures never switch to another transport. Existing verified accounts, pending-approval checks and password reset remain separate. No database migration.

18 focused checks and the full 113-test regression suite passed, including live MySQL rollback tests. Verified JavaScript syntax, pip check, server restart, readiness, health and six-digit form rendering over HTTP. SMTP delivery success and failure paths use mocks in tests. Initial port 465 setup failed certificate chain verification before SMTP authentication. Switched to mandatory STARTTLS on 587 and restarted the server. 19 focused checks passed after the transport change. Gmail authenticated the protected sender over TLS 1.3 (235) and accepted the follow-up test message (250 2.0.0). Mailbox receipt was not confirmed. Live financial features remain disabled.


## Brevo transactional email

Replaced the Gmail sender with Brevo HTTPS, encrypted local configuration and a separate deployment secret. Sender name TeamFund. The development inbox remains explicit. OTP generation, expiry, cooldown, attempt accounting and approval gates are unchanged. 27 focused checks passed. Server restarted and health, readiness and verification page passed. The sender-list endpoint returned 403. The transactional endpoint accepted a single test for the sole pending member with HTTP 201 and a recorded message ID. The test used isolated in-memory challenge state and a read-only member lookup. No MySQL changes.
Inbox receipt confirmed by successful private OTP verification.

The owner manually verified registration, receipt of the six-digit Brevo OTP and administrator approval in the running application. Email verification moves the member to pending approval. Administrator approval is a separate step. No account identifiers, message IDs or codes are included in this record.

## Direct UPI review workflow

TeamPay now supports a versioned shared receiver, encrypted private screenshot evidence, pending/approved/rejected submissions and audited bank review by either administrator. Approval rechecks allocations and reconciles the bank credit in the same transaction as the existing receipt, ledger, register, history and reminder updates. Cash remains available. Only the primary administrator can replace the receiver. The QR preview cannot initiate a transfer. Live collection and lending remain disabled.

Applied revision 0006 to teamfund_test first. The regression run including MySQL passed 118 tests before teamfund_dev was migrated. Both migration accounts were relocked. The subsequent focused run passed 13 tests including a new rollback and reminder retry check. No live transfer or mobile UPI app was tested.

The owner subsequently authorized Direct UPI only for controlled local testing. The development launcher now checks the configured receiver version against a local fingerprint. Verified the URI parameters, 14 focused tests and server readiness. Manual review remains mandatory. No transfer was initiated.

## Contribution settings

The administrator panel displays the saved policy, rate schedule, reminder plan and TeamPay receiver. Missing calendar dates are skipped. Schedule and rate changes record their values in the audit log. The January 2027 policy was verified read-only at ₹200, including administrators and starting new members the following month. No reminder plan was saved, so suggested dates remain inactive. The focused suite passed 27 tests and the restarted server passed health and readiness checks.

## Advance contributions

The later reminder check confirmed the saved schedule is enabled. The dedicated scheduler was stopped at the advance feature restart. TeamPay now accepts advance proof for the next eligible cycle. Approved advances credit a liability until applied to an actual obligation. No schema change was needed. The 39 focused offline tests passed, including approval before and after generation, duplicate prevention and reminder cancellation. Development eligibility was checked read-only. No real payment was recorded or verified during implementation.

## Combined advances and manual loans

TeamPay now offers a 12-month selection window, scheduled rates and per-month release from a single advance receipt. Pending and verified advances protect affected rates. Manual disbursement records and shared-receiver UPI repayments were tested with synthetic loan policies only. Mixed-balance partial UPI repayment awaits an allocation decision. Live lending is disabled. Offline regression results were 111 passed and 20 skipped. The local server restarted with health and readiness both returning 200. No database migration was required.

## Loan rate configuration

Added primary-only monthly rate settings with a 5.00% default, change auditing, borrower confirmation and a per-loan rate snapshot. Verified repayments settle interest first. The 21 focused offline tests passed. MySQL settings access remains unverified. Monthly accrual and live lending remain disabled.

## TeamPay verification

Administrators compare read-only submission details with the receiving bank statement, enter the verified UTR and attest to the credit. The authenticated reviewer and timestamp are recorded automatically. Rejection requires a reason. All 22 focused tests passed and the local web server passed readiness after restart. No real submission was approved during testing.

## Rate reconciliation and agreed interest basis

Future contribution rates now apply to unissued months with in-app notices. Each allocation retains its original receipt and source month. Issued obligations are capped at the outstanding amount and excess stays in the member's advance liability until a later eligible month. TeamPay shows projected shortfalls, surplus and available credit. The selection window remains 12 months.

New loan terms specify reducing-balance simple interest without compounding. Monthly accrual awaits timing and lending requirements. Interest-first repayment and existing rate snapshots remain intact. Live lending remains off. All 48 focused offline tests passed. The restarted server returned 200 on health and readiness. The development profile cannot read the monthly rate setting and needs separately authorized database permissions.

## Manual repayment allocation and rate revisions

The latest instruction supersedes automatic allocation. Members enter only the repayment total, while administrators enter the verified UTR, confirm independent bank verification and assign both principal and interest components. The split must match the total and both balances. No automatic priority applies. Live lending and monthly accrual remain disabled.

The approved loan_rate_settings and future_contribution_rates views were provisioned through tools/rate_views.py on test first and then development. The scoped MySQL rollback test and 48 focused offline tests passed. The restarted development server read 500 basis points and returned 200 for health and readiness. No existing financial records were edited.

## Confirmed loan simulation

Immediate repayment verified with synthetic data. The 7-day to 12-month term defines the deadline only. The form defaults to today in IST and accepts repayments from disbursement onward in payment date order. Same-day and next-day partial and full settlement passed, including zero same-day interest and no early fees. 22 focused tests passed.

Update: either non-borrowing administrator can now directly approve a pending sandbox loan with confirmation and a reason. Voting approval still requires 24 hours and 50% of eligible voters. Decisions preserve ballots, close voting and record the method, server time and authenticated administrator. Direct approval sends private in-app notifications. After extending serialization to sandbox session reads, 27 focused synthetic tests passed. Local restart, health, readiness and route registration verified. No live lending or MySQL changes.

Implemented the persistent local loan sandbox, rupee application and estimate, voter notices, closed-poll review, manual synthetic disbursement and verified UPI repayments. The confirmed daily calculation and proportional allocation in README supersede earlier manual or priority split notes. No live lending, MySQL migration or permission change. Offline regression passed 120 with 21 skipped. Tested duplicate concurrent requests, SQLite reopening, insufficient funds, overdue partial repayment and closure. Decoded a synthetic ₹537.81 loan QR. Restarted locally and verified HTTP 200 for health and readiness.

## Administrator capacity

Revision 0007 tested with rollback and re-upgrade in teamfund_test, then applied to teamfund_dev after the last-seat race and removal checks passed. Both migration accounts relocked with original grants and appointments preserved. An exclusive seat read initially failed with 1142. Shared reads now run under the authenticated primary user lock. Administration lists one primary and up to six additional administrators with individual confirmed actions. All role changes revoke sessions and are audited. Register grants no longer confer rate control. Focused tests passed (50 offline and 19 MySQL). Local restart and readiness verified. Live lending remains disabled.

## Member privacy defaults

All nine configurable sections now default to All active members when unset. Saved rules take precedence. Directory, search, profiles and APIs require active, verified, approved membership. No data migration. 27 focused tests passed. Local restart, health and readiness verified.

## Contribution activity and monthly loan anniversaries

Administrator cash entry is available from Administration and TeamPay. Signed balance snapshots protect against repeated and stale submissions. Cash posts to the existing accounts and advance reservations, with receipts, member notifications and audited administrator identity. Simulated loan cash stays isolated. No schema change. 65 focused synthetic tests passed. Local restart, protected cash page, health and readiness verified.

Update for new sandbox loans only. A seven-day minimum applies once to each principal portion repaid early. IST dates drive read-only day counts and date-specific estimates. Proof must be submitted on the payment date and review requires independent matching date and UTR. Legacy agreements keep their calculation. 32 focused tests passed. Decoded full and partial early settlement QRs. Restart verified with health and readiness HTTP 200.

The directory now shows permitted phone numbers and contribution activity independently of account access. New sandbox loan terms use original-day anniversary accrual and explicit interest-only, full or customized repayment. Existing agreements remain unchanged. In-app interest reminders are evaluated on dashboard and notification access and deduplicated by loan, due date and event. No schema changes. 77 focused tests passed. All three synthetic repayment QRs decoded to the expected amounts and mobile links. Health and readiness returned 200 after local restart. Live lending remains disabled.

## Cash synchronization and reviews

Verified advance balances now appear immediately in My Payments and My History, and separately from issued obligations in the annual register and Excel. Existing January credit was posted correctly. No financial records were rewritten. TeamPay accepts member cash reports and current administrators can review them and record confirmed cash deposits. The linked TeamPay receiver is the only destination. Bank confirmation remains manual.

Revision 0008 passed test upgrade, rollback and re-upgrade before development. Verified scoped review permissions and relocked migration accounts. 57 focused synthetic tests passed. Checked the January credit read-only against the development register and export data. Local restart, health, readiness and API documentation passed. Live lending remains disabled.

## Two primary administrators

Revision 0009 preserves slots 1 through 7 and reserves slot 8 for a second primary. Both primaries share configuration and management permissions. A current password and confirmation protect the second appointment, delegated permissions and sensitive settings. Neither primary can remove or suspend the other. Test migration, rollback, re-upgrade and two-primary MySQL last-seat race passed before development. Existing seats unchanged. Migration accounts relocked. 86 focused tests passed, JavaScript syntax checked, server restarted, health and readiness HTTP 200. No real appointment made.

## Devotional interface

Shared public and authenticated layouts support Divine Ganesh, Hanuman Shakti and Royal Midnight with dark and light modes. Theme preferences are browser-local per member. New browser profiles default to dark. Motion respects reduced-motion preferences. Receipt effects require an approved submission with an issued receipt. Administration order is unchanged. 87 focused tests passed. Edge checked 13 synthetic pages at 390, 768 and 1440 pixels, plus four reduced-motion light-mode checks. Local restart, static assets, health and readiness passed. No database change or live lending.

## Local restart
The launcher validates the DPAPI web profile before importing app.factory. The default app.main:app entry point still validates ambient settings. Conflicting database overrides remain blocked. 20 focused tests passed and the documented launcher returned HTTP 200 on /health and /ready. No schema or business rule changes.

## Historical records and donations preflight

On main with existing local changes, verified isolated Python 3.12.16 and found MySQL80 running with installed server binary 8.0.32. Reviewed login audit evidence, archive staging, contribution issuance and ledger notifications. Pending clarification of the local MySQL exception and administrator scope. No implementation, migration, backup, restart or integration test in this preflight.

Owner resolved both questions. Primary administrators only. Patched MySQL is required before backend work, including local development. Blocked at preflight pending a supported patched instance. The shared MySQL80 service remains unchanged.

## MySQL 8.4 migration checkpoint

Installed official Community ZIP 8.4.13.1 (server reports 8.4.13) as TeamFundMySQL84 under its own virtual service identity. Verified Oracle executable signatures and published ZIP MD5. Only 127.0.0.1 port 3307 listens. TLS 1.3, IP SAN, CA and leaf pins verified. The original MySQL80 service stayed running.

Scoped source snapshot teamfund-mysql80-20261228T143323456869Z.tfbackup, 858017 bytes, SHA-256 5DC397149C7B509117AEC3F8DFA7ABD319DD08CA7804C41FF9F23A5F5C8E1E7A. Authenticated read-back and separate restore completed. All 66 table data streams and eight view definitions matched the snapshot. Development had 88 audit events and two journals. No invalid journals in either schema. Both at 0009. No comparison against subsequent source writes yet.

Offline Pytest 146 passed, 21 skipped, one Starlette deprecation warning. Windows canceled elevation before unlocking web accounts. All four accounts locked at checkpoint. New profile files staged in the private backup folder. Original profiles still in place and incompatible with the updated port check. Pending cutover, live tests, startup and historical feature work.

## TeamFundMySQL84 and historical management at 0011

The fresh TeamFund-only source snapshot teamfund-mysql80-20261228T160622349896Z.tfbackup matched the restored export across all 66 table data streams and eight view definitions. Exact web grants matched before cutover. Protected original profiles were retained. Verified both new connections, then used protected, read-back verified snapshots mysql84-0009-639340709833212796.dpapi and mysql84-0010-639340717344211410.dpapi before schema upgrades. Rehearsed upgrade, rollback and re-upgrade on test for each revision before development. Both services running. No switch of unrelated projects.

Primary-only history and donation workspaces, membership periods, first-login checks, annual and September registers, historical contributions, loans and repayments, expenses, income, opening and reconciliation, encrypted review, corrections, dashboard history and exports implemented. Only scoped routines were granted. No primary appointments or financial records entered in development. Existing themes and dashboard ordering retained.

Full suite with live and January options passed 184 tests. After final validation edits and one additional test, 41 focused tests passed. One existing Starlette warning. Verified Edge widths 390, 768 and 1440 on synthetic contributions, donations and reconciliation. JavaScript syntax passed. Secure restart returned HTTP 200 for health, ready, login and docs. No real workbook supplied. Legacy text dates and explicit review are required. No new concurrency stress run or production recovery drill. No scheduler, live lending, push or public deployment.

Final MySQL history subset passed 3 tests, including a new two-connection collision on one journal key. The competing insert timed out while the first transaction owned the key. After rollback, retry succeeded and its fixture rolled back. This was a database-level check, not an HTTP load test.

## History and donation usability

Implemented primary-only rupee forms and Excel templates, generated identifiers, member and correction selection, IST presentation, contribution grid, draft review and protected document uploads. Existing posting logic, stored procedures, grants and schema revision 0011 retained. No edits to existing financial records.

45 focused tests passed with one existing Starlette warning. Nine synthetic Edge pages checked at 390, 768 and 1440 pixels including conditional fields and entry controls. Both JavaScript syntax checks passed. Pinned MySQL 8.4.13 connection verified at port 3307. Restarted via tools.local_profile serve. Health, readiness, login, docs and both new static assets returned HTTP 200. No live financial writes or full live suite in this UI pass. Include the evidence directory in future backup and recovery checks.

## Member overview and login completed locally

Revision 0012 applied to teamfund_test and teamfund_dev after authenticated backup read-back and test rollback rehearsal. Both contained zero finalized historical records at migration. Original financial records and the eleven summary card queries remained unchanged. Added the primary-only team name, IST welcome, independent charts, champions, opt-in directory joining dates and renewable 30-day sessions. Confirmed the local signing key survives DPAPI reload.

194 tests passed with live MySQL and January options, with one existing Starlette deprecation warning. Headless Edge checked two synthetic overview states and the directory at 390, 768, 1152 and 1440 pixels. All overview checks found eleven cards, the double-width final card and three rendered charts. A separate refresh-only synthetic session automatically rotated and survived closing and reopening Edge. No physical device reboot or 30-day elapsed-time test. Restarted the secure launcher. Health, ready, login, docs and the three new assets returned HTTP 200. Both listeners remain loopback only. No scheduler, lending, push or deployment.

## Member payments, history and Annual Reports completed locally

Added expandable monthly payment cards, advance balances, private receipts and authenticated UPI proof links. The searchable history groups transactions by original date. Annual Reports and its Excel and PDF downloads share one scoped grid. No migration, grant changes or financial record edits. Revision remains 0012.

198 distinct tests passed including MySQL and January integration. The Windows account run passed 180, then 18 temporary-directory setup errors passed on rerun with a fresh workspace temp directory. Existing Starlette warning remains. Synthetic Edge checks covered all three pages at 390, 768, 1152 and 1440 pixels including detail expansion and page overflow. Restarted the secure local launcher. Health, readiness, login and payment CSS returned HTTP 200. Application and MySQL remain loopback only. No scheduler, live lending, push or deployment.

## Member tools completed locally at 0013

TeamPay year cards, loan and voting panels, report downloads, IST notifications with browser read markers, profile and registration privacy, lifetime additional income and dated register exports are implemented. Verified encrypted backup, disposable rollback, both upgrades and scope-limited UPDATE(gender). No existing gender or privacy backfill.

203 distinct tests passed across runs. Initial 188 passed and 15 failures from an IST import corrected, then 48 regression cases and 47 focused cases passed including MySQL and January tests. Existing Starlette deprecation warning remains. Synthetic Edge checks covered 13 pages at 320, 360, 390, 430, 768, 1024, 1366 and 1920 pixels with populated charts, 11 original cards and cross-year UPI selection. Secure launcher restarted. Health, ready, registration and both new assets returned HTTP 200. No scheduler, live lending, push or deployment.

## My Loans and combined Overview

Integrated the three lifetime income cards into the member grid with a double-width final pair. Added member loan summaries, read-only historical cards, repayment progress and expandable details. Accounting review confirmed existing cash, bank, advance and reversal logic. No postings or schema changes required. 86 distinct focused tests passed across runs including MySQL. Edge checked both pages across eight widths, including expanded repayment controls and the desktop 4/4/4/2 arrangement.

## Administrator workspace completed locally

Primary-only chooser and session rotation, server-enforced personal mode, scoped payment and history selection, register downloads, grouped Fund Transactions and administrator styling implemented at revision 0013. No database migration or grant changes. Additional administrators retain existing privileges. The original primary role is used for contribution eligibility even in personal mode.

208 tests passed including live MySQL and January integration with one existing Starlette warning. Focused reruns verified selected history, advances, proof denial, cash transfers and unchanged signed balances. Headless Edge exercised synthetic renders of 32 pages at eight widths, including navigation and member selection. Retests after sidebar animation resolved transient width measurements. Secure local launcher restarted with health, readiness, login and both administrator assets returning HTTP 200. Loopback listeners only. No scheduler, lending, push or deployment.

## 2026-12-29 ? Local prelaunch checkpoint

Prepared `v1.0-prelaunch` on main with the coordinated member and administrator redesign, tests, documentation, secure launcher and migrations through 0013. The latest workspace regression run passed 208 tests, including live MySQL checks. Responsive checks covered 32 synthetic views at eight widths. The local launcher returned HTTP 200 for health and readiness.

A fresh encrypted backup of teamfund_dev and teamfund_test passed authenticated read-back. Both revision markers were 0013. Record counts and ledger balances were unchanged. The backup is stored outside Git in the protected TeamFund Backups directory. Checkpoint preparation involved no financial edits, permission changes or deployment.

## Revision 0014 local update

Added historical entry cards, documented loan totals, primary workspace restrictions and private member queries. Verified encrypted backups mysql84-pre0014-20261229T050347596989Z.tfbackup and mysql84-pre0014-20261229T051005205281Z.tfbackup outside Git. Selected record counts and signed totals by ledger account matched before and after both upgrades. Regression and focused reruns covered 213 passing cases including MySQL rollback checks. Headless Edge checked eight synthetic screens at 390, 768 and 1440 px, including card interaction. The secure restart returned HTTP 200 for health, readiness, login and the support stylesheet.

## Historical loan receipts

Added mandatory historical loan Total Paid with reconciliation and reversal coverage. 37 distinct history and operations tests passed across focused runs. No migration or existing financial edits. Secure restart returned 200 on health and readiness.

## Pre-deployment QA, 29 December 2026

The final run passed 219 tests, including 25 opt-in MySQL cases. Headless Edge passed 720 automated layout samples. Both schemas are on 0014. An encrypted TeamFund-only backup passed an isolated restore with matching selected counts and account sums. The secure server restart passed health and readiness. Release remains blocked. See QA_REPORT.md for the section breakdown, limitations and required Linux checks.

### 2026-12-29 production rehearsal at 0014
21 targeted tests passed across focused runs. Disposable Windows MySQL 8.4.13 passed selected role denials, restricted dump and ten-procedure recovery. Linux, live TLS, age and full role coverage remain release gates. See deploy/README.md.

### Historical Records forms at 0014
27 focused tests passed. Synthetic Edge checks at 390 and 1366 px covered five views and the linked receipt payload posted once through isolated HTTP handlers. Windows launcher restarted with health and readiness 200.

Direct historical membership and inline saves use one authenticated transaction. Four focused tests passed. Desktop and mobile Edge checks used simulated inline responses.

Historical routine saves use the authenticated primary session. Eight focused tests and six JavaScript confirmation routing checks passed, including mixed reversal protection.

Historical loan payment details simplified. Six focused tests passed for direct saving, access, linked receipts, duplication, legacy reconciliation and reversals.
