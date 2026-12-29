# TeamFund pre-deployment QA · 29 December 2026

**NOT READY FOR DEPLOYMENT.** Local verification covers revision 0014. No release, public traffic, real mail, money movement, scheduler activation or live lending was authorized or attempted.

## Results

Counts below assign each pytest case once by its main test file or purpose. Coverage overlaps across sections. Browser samples and operational checks are separate units. A zero in the skipped column refers only to scheduled automated cases. Unexecuted scenarios follow the table.

| Phase | Area | Executed | Passed | Failed | Skipped | Evidence and findings |
|---|---|---:|---:|---:|---:|---|
| 1 | Authentication | 26 | 26 | 0 | 0 | Identity, OTP and member tools. Registration, approval, expiry, reset, cooldown, logout, mocked Brevo and privacy on all four gender choices plus legacy accounts. Existing preferences persisted. |
| 2 | Workspace selection | 6 | 6 | 0 | 0 | Workspaces and appearance. Primary switching, denial, revoked sessions and the additional administrator path. Edge checked heading colors, focus and card placement. |
| 3 | Member workspace | 8 | 8 | 0 | 0 | Member overview and payments. Joining dates, champions, refunds, cross-member denials, original receipt dates, refresh rotation and restart. Historical summary omission corrected. |
| 4 | Administration | 12 | 12 | 0 | 0 | Workspace tests and the asset/form check. Approval, grants, privacy, contribution policy and separation of personal actions. Missing guide stylesheet supplied. Settings live inside existing sections. |
| 5 | Historical records | 25 | 25 | 0 | 0 | History and history UI. Eligibility, periods, closed months, partial allocations, loan declarations, reconciliation, imports, evidence, duplicate prevention, correction and reauthentication. |
| 6 | Finance | 27 | 27 | 0 | 0 | Finance, manual finance, loan lab and independent journal fixture. Cash, bank, loan interest, corrections, race cases, independent available balance and report comparison. |
| 7 | TeamPay | 20 | 20 | 0 | 0 | Advances, cash, UPI and January UPI. Synthetic authorized receiver, QR decoding, UTR and proof handling, partial payments, rollover, verification and replay. |
| 8 | Reports and notifications | 15 | 15 | 0 | 0 | Operations, queries and January reminders. Export routes, date rules, suppression, retry, privacy, read positions, replies, resolution and reopening. Reports trend now uses the annual register. |
| 9 | Security and MySQL | 24 | 24 | 0 | 0 | 23 MySQL live-module tests and the private query input and throttling test. Role denials, immutable rows, TLS, literal SQL-like search strings, escaped text and request limits. CSRF, session and upload checks also run in other sections. |
| 10 | Edge layout samples | 720 | 720 | 0 | 0 | 45 synthetic views × 8 widths × 2 modes. Separate from pytest. |
| 11 | Release configuration | 56 | 56 | 0 | 0 | Backup, deployment, local profile, offline and startup tests. Includes static configuration assertions and mocked production requests. Linux rehearsal remains blocked. |
| 12 | Final regression | 219 | 219 | 0 | 0 | Sum of the pytest rows above. Includes 25 MySQL cases counting both January fixtures. No additional test count for reruns. |

## Verified behavior and fixes

- The full suite used the isolated Python 3.12.16 environment, the tests directory and both MySQL opt-ins. The first run had 218 passes and one incorrect assertion in the new reconciliation test. Eight input rows include one membership period, so only seven journals are expected. The test was corrected. The final run is reported above. One existing Starlette TestClient deprecation warning remains.
- The 14 dashboard cards previously omitted historical contribution receipts and dues. The Reports trend read only live obligations. Both workspaces now use the published anonymous totals for historical months, and the report trend uses the scoped annual register. A synthetic September–December fixture confirmed ₹300 paid and ₹500 pending. Monthly October totals were ₹100 paid and ₹100 pending.
- From original amounts in paise, cash = 30000 − 10000 + 5500 + 1000 − 800 = 25700. Bank = 500 + 700 = 1200. Available = 26900, with no reserved advances in this fixture. Donation and income were counted only through the bank. Principal outstanding was 4000 and interest received was 500. All seven journals balanced. Advance and refund tests use separate fixtures. Both XLSX cells and PDF text agreed on available funds, donations and other income.
- Historical contribution amounts are entered manually per receipt. The annual Total Paid is calculated from those receipts. A separately editable annual figure would conflict with the earlier requirement for an automatic annual sum. No independent override was added. Historical loan Total Paid remains mandatory and editable. A browser check changed expected repayment to ₹108 while actual paid stayed ₹65. Unverified splits stay in reconciliation.
- The missing shared guide stylesheet now loads. The release runtime and restore guard now target 0014 instead of 0005. Production imports the factory directly. The Compose backup includes stored routines and the restore check requires all ten expected procedure names. These file changes did not grant privileges or execute a deployment.
- Git and Docker exclusions were extended for private mail, encrypted archives and evidence. Sample paths were checked with Git and the candidate commit was screened. Ignore rules cannot prevent force-adds, renamed secrets or arbitrary sensitive content. Enforce secret scanning and protected review before any remote push.

## Browser and route evidence

Headless Edge rendered synthetic HTML from the application with its local CSS and scripts on loopback. The harness used an isolated browser profile, reduced motion and an iframe without production response headers. It did not authenticate to the real local database or test a public proxy. Widths were 320, 360, 390, 414, 768, 1024, 1366 and 1920 pixels, each dark and light.

- Member views covered Overview, directory, member detail, payments, history, annual register, TeamPay, loans, voting, reports, notifications, profile, sharing and Help & Queries.
- Administrator views covered the chooser, administration and approvals, directory and detail, payments, history, annual register, TeamPay, cash, loans, expenses, Fund Transactions, historical records, donations, reports, import archive, contribution settings, notifications and Member Queries. Additional samples covered seven historical tabs and five public authentication pages.
- The initial browser process timed out. The next pass incorrectly applied the 14-card dashboard expectation to Reports and Fund Transactions. Limiting that assertion to the two dashboards produced the final 720 samples with no detected errors. Checks covered page width, control bounds, navigation, rendered scripts, chart initialization and chooser placement. The harness exercised 162 disclosure toggles, 134 selector changes, 50 dialog opens, 195 menu cycles and 48 trend-chart checks. It attempted focus on 533 controls and checked accessible text on 196 buttons.
- Synthetic HTTP checks reached 145 distinct role/link combinations including 83 attachment responses. The home redirect was followed separately to a successful member page. All 41 distinct form destinations matched POST routes after removing query strings for route matching. This does not mean every form was submitted. No blanket claim is made for every button, every modal outcome, every chart data point, every export cell, every combination of filters or full visual and accessibility sign-off.

## Database integrity and restart

Both dedicated port 3307 schemas reported revision 0014 over pinned TLS 1.3. The MySQL binary file version was 8.4.13.1. Both migrators stayed locked. The original MySQL80 service was untouched.

The TeamFund-only encrypted backup `mysql84-qa-20261229T052706171045Z.tfbackup` passed authenticated read-back and source digest comparison. It resides in the protected Backups folder outside Git. A separate temporary MySQL instance with TCP, X Protocol and scheduled events disabled restored the dump over local shared memory. An initial comparison differed because the Windows client emitted CRLF. Normalizing line endings before comparing the same data produced a match for both restored schemas. No existing schema was used as the restore target.

For each schema the before and after checks compared counts of journals, journal lines, orders, splits, bank entries, historical records, historical periods, cash submissions, verified allocations, obligations, rates, cycles, import batches and users. Every signed ledger sum by account matched. No journal had fewer than two lines or a nonzero sum. These checks do not establish byte-for-byte equality of every row or recovery of evidence stored outside MySQL.

The secure local launcher restarted on loopback. The protected session key file was unchanged. Health, readiness, login and the two checked stylesheets returned HTTP 200. No TeamFund scheduler process matched the launcher check.

## Deployment blockers and limits

1. Docker and Nginx were unavailable locally. Compose YAML, image pin formats, port isolation, TLS configuration, dependency lock syntax, shell syntax and mocked production guards were checked. Windows pip check and nine application JavaScript syntax checks passed. No Linux build, certificate-chain test, live HTTPS ingress, container migration, Linux scheduler lease or production restore was performed. No dependency vulnerability or image provenance clearance is implied.
2. The production grant template still targets an older schema. It lacks reviewed routine creation and definer rights, query grants, gender updates and newer table access. A restricted backup account must demonstrate complete routine export. Verify the exact Linux MySQL server version against the pinned image and strict runtime check. Do not bypass version or grant checks.
3. Production uses mounted secrets for the session key, mail and Fernet archive encryption. Existing DPAPI content is Windows-bound. Historical evidence storage still requires a secure Linux implementation and recovery plan. External evidence, key escrow, persistent production sessions and Brevo delivery need an isolated rehearsal.
4. Authentication, privacy and malicious-input checks used synthetic fixtures. This is not a penetration test, an exhaustive role matrix or an independent audit of every calculation. Before release, complete remaining interactive and visual checks, verify production recovery with grants and keys and obtain owner approval.

No public deployment or Git push was performed.
