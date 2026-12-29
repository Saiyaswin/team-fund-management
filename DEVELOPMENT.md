# TeamFund development guide

TeamFund tracks member contributions, cash deposits, bank receipts, expenses and loans in INR. It combines private dashboards with an audited double-entry ledger.

Use synthetic data for local development. Live lending and public deployment remain disabled. The latest documented local Alembic revision is `0014`. See [local MySQL operations](MYSQL_LOCAL.md) before using a provisioned database. Do not repeat provisioning.

## Local prelaunch checkpoint

The local tag `v1.0-prelaunch` captures the member and administrator workspaces, session-based switching, contribution and payment history, annual reports, historical records, income summaries and isolated loan simulation. TeamFundMySQL84 runs on loopback port 3307. Use the secure local launcher with the existing Windows profiles. Credentials, private evidence, local loan simulations and encrypted backups stay outside Git.

The checkpoint records a development build. Public deployment, live lending and scheduled processing remain disabled.

## Quick start

Run the [Windows setup](#windows-development-setup) once. For a database-free preview, start the server from the repository root with database access disabled.

```powershell
.\.venv-312\Scripts\python.exe -E -s -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open [TeamFund](http://127.0.0.1:8000/) or [API documentation](http://127.0.0.1:8000/docs). The preview reads process environment variables and defaults to `DB_ENABLED=false`. In this mode, readiness returns HTTP 503 and account features require the provisioned server.

## Start the provisioned application

In PowerShell from this checkout, run only one server on port 8000.

```powershell
.\.venv-312\Scripts\python.exe -E -s -m tools.local_profile serve
```

Open [Swagger](http://127.0.0.1:8000/docs), [OpenAPI](http://127.0.0.1:8000/openapi.json), [liveness](http://127.0.0.1:8000/health) or [readiness](http://127.0.0.1:8000/ready). Swagger uses CDN assets. Readiness checks the database session and SELECT 1.

## Windows development setup

Use PowerShell in the repository root. A fresh clone needs a separately approved isolated `.venv-312` created with 64-bit CPython 3.12.16. The tested pip version is 26.3.1. In VS Code select `.\.venv-312\Scripts\python.exe`.

Optional activation for the current shell is `.\.venv-312\Scripts\Activate.ps1`. Run `deactivate` to exit. If activation is blocked, the explicit commands below work without changing execution policy.

```powershell
.\.venv-312\Scripts\python.exe -I --version
.\.venv-312\Scripts\python.exe -I -m pip --version
.\.venv-312\Scripts\python.exe -I -m pip --isolated --disable-pip-version-check --no-cache-dir install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements-dev.txt
.\.venv-312\Scripts\python.exe -I -m pip --isolated check
```

For runtime only, use `-r requirements.txt` in place of `-r requirements-dev.txt` in a clean approved environment. The development file includes runtime requirements. Both files pin direct and transitive versions and SHA-256 hashes for Windows x64 wheels. Other targets require separate resolution and testing. For approved updates, resolve both groups together on the target platform using pip's dry-run JSON report, check PyPI advisories and hashes, then validate the new pins in isolation.

Keep credentials outside Git, leave [.env.example](.env.example) as a template and keep integrations disabled. Further database changes require separate approval.

## Tests

For offline tests and SQL previews, leave `TEAMFUND_LIVE_TEST` unset. These commands do not apply migrations.

```powershell
.\.venv-312\Scripts\python.exe -E -s -m pytest -q tests
.\.venv-312\Scripts\python.exe -E -s -m alembic upgrade head --sql
.\.venv-312\Scripts\python.exe -E -s -m alembic downgrade head:0008 --sql
```

The downgrade preview stops at 0008 because that revision checks for existing cash submissions before rollback. A full rollback requires a separately approved disposable database.

### Opt-in MySQL tests

The complete suite requires the local test profile. Transactions roll back synthetic fixtures. Auto-increment counters can advance. Use a unique temporary directory to avoid Windows ACL conflicts.

```powershell
$env:TEAMFUND_LIVE_TEST = '1'
try {
    .\.venv-312\Scripts\python.exe -E -s -m pytest -q tests --basetemp="tmp\pytest-$([guid]::NewGuid().ToString('N'))" -p no:cacheprovider
} finally {
    Remove-Item Env:TEAMFUND_LIVE_TEST
}
```

### Database connections

The dedicated local Windows service is `TeamFundMySQL84` (MySQL Community 8.4 LTS, 127.0.0.1 port 3307). Start it in elevated PowerShell if stopped. Leave MySQL80 running independently as the rollback source.

```powershell
Start-Service -Name TeamFundMySQL84
Get-Service -Name TeamFundMySQL84
```

Run the application as the original Windows user after the four encrypted profiles have been switched to port 3307.

```powershell
.\.venv-312\Scripts\python.exe -E -s -m tools.local_profile serve
```

Check http://127.0.0.1:8000/health and http://127.0.0.1:8000/ready. The launcher requires a matching IP SAN and pinned CA and server certificates. Renew the private certificate before expiry and review both pins before restarting. Do not enable the old TLS exception. The legacy backup utility targets port 3306. Its `--teamfund` option limits a source snapshot to teamfund_dev and teamfund_test.

Strict identity verification is the default. The approved local profile checks the CA, actual peer and leaf fingerprint before authentication. No online production connections are supported.

### Private local profiles

The local launcher reads only the ignored .env web profile. The separate .env.test, .env.migration and .env.test-migration profiles have different accounts. DB_PASSWORD_DPAPI is encrypted for the current Windows user. Never copy these files into Git or supply administrator credentials to the application. Keep these files private even though encrypted. Anyone running code under the same account can decrypt them.

### Backup integrity

The encrypted logical dump stays in `%LOCALAPPDATA%\TeamFund\Backups`. The original Windows account and machine are required for the DPAPI-wrapped AES-GCM key. To recheck a completed file privately, run `.\.venv-312\Scripts\python.exe -IB tools\local_backup.py "FULL_PATH_TO_FILE.tfbackup"`. This authenticates the encrypted stream and checks dump markers. It does not restore data. Never restore the shared dump over MySQL80. A separate isolated restore rehearsal is still necessary.

## First administrator and local mail

1. With the server running, open [TeamFund](http://127.0.0.1:8000/) in a current browser that supports Secure cookies on loopback. Use the exact address, JavaScript and cookies. [Register](http://127.0.0.1:8000/register) a synthetic owner, using a controlled mailbox (or example.test in local-inbox mode), a synthetic mobile number and a unique password of 12–128 characters. Age and address are optional. Ten domestic digits default to +91. Use a leading + and country code for international numbers.
2. For Brevo, enter the received code at /verify. Only in local-inbox mode, open a second PowerShell at the repository root and run:

   ```powershell
   .\.venv-312\Scripts\python.exe -E -s -m tools.local_mail
   ```

   Reveal only the latest code for the intended account. Enter it on [Verify email](http://127.0.0.1:8000/verify). Keep the screen and clipboard private. Verification moves the account to pending approval. Close the inbox. It uses Windows DPAPI under %LOCALAPPDATA%\TeamFund\Mail. Anyone using the same Windows account can read this synthetic inbox. It does not establish ownership of an external mailbox.
3. In a private interactive terminal on the approved machine, run the one-time command:

   ```powershell
   .\.venv-312\Scripts\python.exe -E -s -m tools.primary
   ```

   Enter the verified pending email, its TeamFund password and the local MySQL administrator password at the hidden prompts. Do not put credentials on the command line or in chat. The operator command verifies the password and pending status, then claims slot 1 and records the decision in one transaction. It refuses a second bootstrap. The web application cannot create the primary slot.
4. [Sign in](http://127.0.0.1:8000/login). [Administration](http://127.0.0.1:8000/admin) shows verified requests. Any administrator can approve or reject. The original primary can select Appoint Second Primary Administrator for an eligible active, verified, approved member without an administrator role. Confirm using the current password. Neither primary can remove, suspend or demote the other. Confirm changes to grants, rates, policy, reminders and receiver settings with the current password. Either primary can appoint up to six additional active, verified, approved members, remove their roles, or delegate suspension and register access. All administrators can verify payments, approve sandbox loans, record simulated disbursements and verify repayments subject to the existing borrower restrictions. Role or grant changes require a fresh login. Ordinary approved accounts reach [Member home](http://127.0.0.1:8000/member).

[Forgot password](http://127.0.0.1:8000/forgot) uses the same inbox. Enter the latest code on [Reset password](http://127.0.0.1:8000/reset). Reset codes last 15 minutes and verification codes last five minutes. Each is single-use and a resend replaces the previous code. Code messages are removed from the local inbox on a refresh after expiration.

Production uses its own mounted Brevo key. Rotate and revoke the obsolete Gmail app password separately.

This is a single-worker development implementation. Restarting resets in-memory throttles. The secure Windows launcher persists its separate session signing key with DPAPI. Access tokens expire after 10 minutes. A valid refresh rotates the session and renews the 30-day inactivity window. Closing a browser does not revoke the session. Sign out before leaving a shared device. The browser uses Secure, HttpOnly, SameSite=Strict cookies. JSON writes require a matching signed X-CSRF-Token header from the rendered page. Session access is rechecked against MySQL. Distributed throttling, shared signing-key lifecycle and production HTTPS remain deployment work.

## Workspace

After sign-in, use [Members](http://127.0.0.1:8000/members), [My Profile](http://127.0.0.1:8000/profile) and [Privacy](http://127.0.0.1:8000/privacy). Search by member number or a shared name. Names, mobile and email are one contact group. Age and address stay owner-only. Change the name, age or address in My Profile. Login identifiers remain fixed. Each of the nine categories defaults to All active members for verified, approved accounts. Saved preferences take precedence. Select active recipients or share with all active members, then save that field. Choose Private to revoke.

[My Payments](http://127.0.0.1:8000/payments) previews combined outstanding months. [My History](http://127.0.0.1:8000/history) filters by obligation year, month and method. [Annual register](http://127.0.0.1:8000/register-year) shows personal rows unless the viewer has register access. Only the primary may set contribution rates. Summary cards and the locally hosted Chart.js 4.6.4 chart use obligation months. The dashboard derives liquid funds from signed cash and bank lines. Loan principal and unsettled collections are excluded.

## Financial sandbox

Use synthetic records only. Amounts are integer paise unless marked ₹. Either primary administrator can configure the shared UPI receiver or change rates. Any administrator can review direct UPI submissions.

### Direct UPI in TeamPay

**Advance contributions.** In TeamPay, select one or more upcoming months. The local selection window shows up to 12 months, starting with the next eligible cycle. Each amount uses the scheduled rate less prior approved advances. Adjust individual amounts for partial payments. The shared receiver QR and mobile link use the selected total. If already paid, submit the matching total, 12-digit reference, payment date and cropped screenshot without transferring again. Any administrator must independently verify the credit. New scheduled rates apply to unissued months. TeamPay shows remaining amounts and projected surplus. At issuance, excess stays linked to the original receipt and covers future eligible months after their own reserved payments. Members receive in-app notices.

**[Record Cash Payment](http://127.0.0.1:8000/cash)** is available to all current administrators from Administration and TeamPay. Search by member number or name. Select the date in IST and update balances before entering amounts. For contributions, distribute the exact cash total across the applicable months. Advance payments stay reserved until allocation. Confirm physical receipt and retain the voucher number. Check existing receipts before retrying if the connection drops. No bank reference is needed. Cash loan repayments use simulated funds only and require an administrator other than the borrower.

**Live lending remains disabled.** The local Loans sandbox starts with ₹10,000 of simulated liquidity. Never pay the genuine QR or mobile link. Use only synthetic details, screenshots and statement evidence. Either primary administrator sets the monthly rate for new applications (default 5%). The accepted rate stays fixed. New loans use original-day monthly anniversaries, clamped in shorter months. Interest is simple, based on principal and actual elapsed IST days per anniversary period, rounded half-up to ₹0.01 cumulatively per period. Include disbursement and exclude repayment. Maturity is fixed. Overdue principal continues to accrue without compounding or penalties. Previous agreements keep their daily rate convention and proportional split.

Choose a nonbinding repayment preference when applying. Pay Interest Only accepts partial amounts oldest first. Full Payment settles all amounts. Customized Payment covers interest plus selected principal. New loans have a seven-day interest minimum on each portion of principal repaid early. Interest-only payments do not trigger this minimum. Submit proof on the payment date in IST. Future dates show estimates only. The reviewer independently enters the bank credit date and UTR. Later review does not add interest to a verified earlier payment. In-app alerts appear on dashboard or notification access from three days before the due date and one day after if overdue, once per event.

The Members directory uses contact visibility for email and phone, and monthly payment status visibility for activity. Inactivity starts after 12 calendar months from approval or the last qualifying contribution, whichever is later. Positive net verified amounts count, including partial payments, advances and each advance allocation month. Activity never changes access, roles or obligations.

Approval produces a TF advance receipt. The bank credit is reserved as a liability until cycle generation applies it to that member and month. Late approval applies it immediately if the obligation already exists. A partial payment leaves the remainder due. The scheduler must run for automatic cycle generation. A change in eligibility or an outstanding balance too small to accept the credit requires administrator review.

1. On [TeamPay](http://127.0.0.1:8000/teampay), enter an outstanding contribution amount to show the authorized QR and mobile link. These can transfer real money. Only the local development launcher reads the receiver fingerprint in `%LOCALAPPDATA%\TeamFund\direct-upi.sha256`. Removing that file and restarting disables payment links. Changing the receiver requires fresh authorization and preserves pending submissions against their original destination.
2. Members enter rupees against their own outstanding months, confirm the total and provide the 12-digit UTR, date and a synthetic PNG or JPEG up to 5 MB. Only the owner and administrators can retrieve the encrypted screenshot. A pending submission posts nothing.
3. Any administrator checks the actual receiving bank statement independently. Match the receiver, amount and date against the submitted details, enter the verified UTR and confirm the credit. TeamFund does not retrieve bank data. Rejection requires a reason. Approval records the signed-in administrator and time, reconciles the credit and issues a receipt. References cannot be reused, including after rejection.

### Cash, transfers and legacy sandbox orders

1. In [TeamPay](http://127.0.0.1:8000/teampay), enter partial or full amounts against one member’s open months. Use a fresh uppercase alphanumeric reference. The QR represents a non-routable sandbox intent. No real payment app, provider, webhook or bank network is connected.
2. For a UPI or bank simulation, record the independent synthetic credit under [Ledger](http://127.0.0.1:8000/ledger). Enter its row number, matching reference, date, destination and amount when verifying the order. For cash, record the voucher. For gateway simulation, explicitly choose sandbox capture and use the displayed simulation identifier. These are operator simulations, never evidence of real payments. An order alone creates no receipt.
3. Review TF receipts and individual splits under TeamPay. A refund requires a reason, separate reference and allocation amounts. Settle gateway receipts before refunding. Use Ledger for fees, deposits, signed statement rows, unmatched investigations and journal matches. Match a bank reference without its BANK prefix.
4. [Expenses](http://127.0.0.1:8000/expenses) stores private inert UTF-8 text receipts only, up to 3500 bytes. No arbitrary image, PDF or binary uploads. Request corrections, reverse once with a reason and rebook under a fresh reference.
5. [Loans](http://127.0.0.1:8000/loans) accepts sandbox requests. Use [Voting](http://127.0.0.1:8000/voting) within 24 hours. Any non-borrowing administrator can choose **Approve After Voting** after 24 hours with at least 50% of all eligible votes in favor, **Direct Approve** with a reason and confirmation while pending, or **Reject Loan**. Direct approval ends voting, retains ballots and sends in-app notices. Expand Decision audit for the recorded administrator, time and reason. Record a simulated transfer separately. Submit repayment proof and review matching synthetic credit under Loans in date order.

## Notifications, imports and statements

Either primary administrator can approve or pause [payment reminders](http://127.0.0.1:8000/notifications). The initial proposal is 09:00 IST on days 1, 5, 10, 15, 20, 25 and 30. The scheduler skips dates missing from a month. Either primary administrator can also edit the schedule in [Contribution settings](http://127.0.0.1:8000/contributions). No reminders run before approval. Use one scheduler process as shown below. The dedicated local worker uses the Brevo profile. Do not start it without permission to send notifications. A sent status means accepted by the configured transport. Connection refusal retries after 2, 4 and 8 minutes. Review ambiguous sends manually. Same-day catch-up runs after the configured time, older reminders expire. Cleared months stop generating reminders. Payment confirmation mail uses the same worker.

[Annual register](http://127.0.0.1:8000/register-year) includes an Excel download. In [Reports](http://127.0.0.1:8000/reports), choose the year and monthly period, then Apply. Downloads show integer paise. Ordinary members see only their own contributions. A delegated contribution manager can report team contributions. The primary alone can export expense, loan, cash, bank and ledger data. PDF uses a Western text font. Use XLSX to preserve Unicode. Keep downloaded files private and outside Git.

[Import archive](http://127.0.0.1:8000/imports) is primary-only. Download the blank XLSX template and keep the headers and one sheet. Format dates as text and use ISO dates. Include each synthetic member once per complete batch. Use globally unique source references and whole paise. No formulas, links, macros or passwords. Example rows in column order, with blank cells between separators:

```text
MEMBER       | M01 | M01 | 2020-01-01 |       |      |     | Synthetic Member
CONTRIBUTION | M01 | C01 | 2020-01-02 | 20000 | CASH |     |
LOAN         | M01 | L01 | 2020-02-02 | 50000 | CASH |     |
INTEREST     | M01 | I01 | 2020-03-02 |   500 |      | L01 |
REPAYMENT    | M01 | R01 | 2020-03-03 | 50500 | UPI  | L01 |
```

Review the preview before confirming. The archive retains encrypted normalized history and duplicate keys. Reopen it through Import history. Historical claims never create login identities, verify payments, open loans or change current balances. Reconciliation and approval of opening balances are separate decisions. Preserve Windows DPAPI access for recovery.

## Monthly job

Either primary administrator can activate [contribution settings](http://127.0.0.1:8000/contributions). Confirm whether administrators contribute, whether new approvals start immediately or next month, and a future start month. Activation fixes the initial ₹200 rate. Either primary administrator can schedule or revise rates for future, unissued months starting with the first approved cycle. Review choices carefully. No historical edits or retroactive changes.

After approval, keep one dedicated scheduler running in a separate PowerShell window from the project root.

```powershell
.\.venv-312\Scripts\python.exe -E -s -m tools.contribution_scheduler
```

The process checks on startup and wakes at midnight on the first in Asia/Kolkata (modern UTC+05:30). It retries the current month on restart. Keep the machine awake and the process running for on-time generation. Entire missed months need manual review because historical membership cannot be inferred from the current roster. No Windows task is installed. Existing amounts are preserved after suspension or role changes. Before activating, review any suspension, reinstatement or mid-cycle exception with the owner. No automated waivers.

## Brevo verification

The owner manually confirmed registration, OTP delivery and administrator approval. A verified email alone does not activate membership.

Use a verified Brevo sender address and a dedicated transactional API key in the Windows setup dialog. Windows DPAPI protects the sender profile outside Git. TeamFund uses certificate-verified HTTPS to POST to https://api.brevo.com/v3/smtp/email with sender name TeamFund. Provider acceptance does not guarantee inbox receipt. Message IDs, status codes and sanitized failures are recorded in `%LOCALAPPDATA%\TeamFund\brevo-events.jsonl`. Keep this file private.

```powershell
.\.venv-312\Scripts\python.exe -E -s -m tools.brevo_setup
```

The normal local server uses Brevo for authentication mail. A missing profile or Brevo API error does not switch to the local inbox. Rerun setup to replace credentials, then revoke the previous API key. Protect the Windows login and %LOCALAPPDATA%\TeamFund directory. To test without sending mail, explicitly use `tools.local_profile serve --local-inbox` instead of the regular serve command. Use synthetic identities and a controlled mailbox for Brevo testing.

On [Verify email](http://127.0.0.1:8000/verify), enter the registered address and latest six-digit code. Codes last five minutes, are single-use and stop after five incorrect attempts. Wait 60 seconds before requesting a replacement. Account limits include four issuances in ten minutes and fifteen failed guesses in fifteen minutes. Requests also have browser-facing email and IP throttles. Pre-upgrade verification links require a fresh code. Successful verification still requires administrator approval.

## Project guide

Start with [progress](PROGRESS.md) and [phase gates](ROADMAP.md). Review [requirements](REQUIREMENTS.md), [architecture](ARCHITECTURE.md) and [database design](DATABASE_SCHEMA.md) together. Future contributors follow [AGENTS.md](AGENTS.md).

See [Phase 15 deployment preparation](deploy/README.md) for the isolated Linux stack, secret files, HTTPS, migration roles, backups and rollback. No public deployment is approved.

## History and donations on revision 0011

Open [Historical Records](http://127.0.0.1:8000/records) or [Donations & Other Income](http://127.0.0.1:8000/donations) as a primary administrator. Only approved, verified website members with successful login evidence appear for mapping. The dashboard and My History show a member’s own finalized history.

1. Record one membership period per join or rejoin. Enter eligibility, first contribution month and the confirmed monthly rate in rupees. Use up to two decimal places. For closed eligible periods enter the last eligible month explicitly. Choose the period to correct and enter a reason. Resolve conflicts with existing financial records before confirming.
2. The server generates identifiers. In the contribution grid, choose a payment date and method, then enter separate payments across members and months. Blank cells have no effect. For a multi-month payment list months in allocation order. The final month may be partial. Use the confirmed per-payment rate. Historical months run from September 2025 through December 2026. Existing January 2027 issuance remains separate.
3. Download the single-sheet Excel templates on the relevant tabs. Use plain values, ISO text dates, no links or formulas, up to 300 rows and 512000 bytes. Large encrypted drafts may require splitting. A name-first contribution grid supports month headings, date cells and a monthly totals row in rupees. New templates label money columns in INR. Retain the original units in older source-column templates. Map each name manually. Blank cells generate no payments. For name-first loan or repayment sheets, review imported fields and retained notes. Explicitly enter repayment splits. Never treat a return note as proof of full repayment.
4. Attach a flat PDF up to 4 MB, or a JPG or PNG up to 10 MB. Images are resized and re-encoded as PNG. PDFs with active content, links, forms or unsupported layouts are rejected. Private evidence notes remain available. Review all rows, correct errors and preview changes before password confirmation. Historical loans retain the documented calculation method. Outstanding interest uses an explicitly supplied agreed total. Otherwise it remains unassessed. Enter anonymous donors as Anonymous without a member link. Verify bank and UPI receipts against the designated account before confirming.
5. Use Financial Reconciliation for documented carry-in before September 2025, allocation of unknown methods and reversals. Each asset may have one active opening entry effective September 1. Never include itemized later receipts in that opening. Review the original in Import and Correction History, reverse dependent records first, then preview a replacement. Unallocated amounts and outstanding principal are excluded from available cash and bank. Use the Reports and history filters for PDF and Excel exports.

The old Import archive remains evidence-only. No records from screenshots or external files have been posted. Test a sanitized copy of the actual legacy workbook before relying on its layout.

## Member overview and sign-in

A primary administrator can change the team name under Administration after password confirmation. The default is TeamFund. The member banner uses the earliest finalized historical joining date. Members can share that date in Privacy Settings. It starts private and also respects contact and status visibility.

The progress charts use contribution months from September 2025. Historical periods and allocated payments appear alongside issued current obligations. Future months do not add pending amounts. The existing eleven cards retain their original financial sources. Look under My Payments or My History for detailed advance credits.

Champions reset each calendar month in India. Only full qualifying payments count. The original payment date or verified completion timestamp determines order. For an exact tie the lower member number comes first. When a date has any unknown completion times, the entire day uses member-number order. No approval time is substituted. Hidden names and statuses are excluded.

After upgrading from the old in-memory signing key, sign in once. The Windows launcher keeps its new key at %LOCALAPPDATA%\TeamFund\session-key.dpapi. Losing or replacing that key invalidates existing cookies. Password resets, suspension, revocation and sign-out continue to invalidate sessions. Production uses its own configured key.

## Member tools and privacy

Local revision 0013 supports optional gender on profiles. Start with the secure local launcher as before. TeamPay keeps selected months across year changes within a payment form. Annual Reports uses original receipt dates even for advances. Notification read markers are local to this browser and member.

## Administrator and member workspaces

Primary administrators choose Administrator or Member after login. Switch Workspace opens the same chooser. Switching applies to this browser session across tabs. Reload a stale tab before continuing. Additional administrators retain their assigned seats and permissions. Other members go directly to their personal overview.

In Administrator mode, primary seats can find an approved member in Payments or History and apply the selection. The Annual Reports download panel uses the selected year. Fund Transactions groups entries by journal and shows positive magnitudes. Expand a journal to see debits and credits.

## Pre-deployment QA, 29 December 2026

See [the pre-deployment QA report](QA_REPORT.md) for the tested revision, section counts, backup drill, fixes and release blockers. Local test success does not authorize deployment.
