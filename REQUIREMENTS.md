# TeamFund requirements

This is the target specification. See [Progress](PROGRESS.md) for implementation status and [Roadmap](ROADMAP.md) for acceptance gates.

Build a professional, secure, responsive, production-oriented financial management web application for managing team contributions, loans, expenses, voting, payments and financial records.

## DEVELOPMENT ENVIRONMENT

Current workspace:
C:\Users\yaswi\all my projects\team-fund-management

Git repository is initialized on the main branch.
The approved isolated environment is Python 3.12.16 in .venv-312. Preserve the original Python 3.10.4 environment.
MySQL Server 8.0.32 is running locally on port 3306.
Local TeamFund authentication and cross-schema denials were verified in Phase 2.

Use supported Python 3.12. The owner approved [MySQL 8.0.32 on MySQL80](MYSQL_LOCAL.md) as a temporary local development and synthetic testing exception only. Use separate schemas and identities. Preserve other projects and global server settings. Migration to a supported, security-patched MySQL release and successful validation on that target are mandatory before production deployment.

## TECHNOLOGY STACK

Frontend:

- HTML5
- CSS3
- JavaScript
- Bootstrap 5
- Chart.js
- Jinja2 templates

Backend:

- Python
- FastAPI
- SQLAlchemy 2
- Alembic
- MySQL
- PyMySQL
- Pydantic
- JWT authentication
- Argon2id password hashing

Supporting technologies:

- APScheduler with a dedicated scheduler process
- Brevo transactional email notifications over HTTPS
- Python QR code generation
- OpenPyXL for Excel
- ReportLab for PDF
- Pytest for testing
- Git for version control
- Docker and Nginx for deployment
- HTTPS for production

Use a modular monolithic architecture.

## 1. ADMINISTRATION AND USER MANAGEMENT

The application must support a maximum of eight administrators and unlimited members.

Two primary administrators with equal authority:

- Full administrative authority.
- The original primary may appoint one eligible second primary. Neither can suspend, demote or remove the other. Require current password and confirmation for this appointment, grant changes and sensitive settings.
- Either primary can appoint and remove up to six additional administrators from active, approved and verified members.
- Can grant, modify and revoke individual suspension and register permissions.
- Can approve or reject new members.
- Can manage contributions, payments, loans, expenses and reports.
- Can manage the designated receiving bank account.
- Can suspend member accounts.
- Can review audit logs.

Additional administrators:

- Must be appointed by either primary administrator.
- Can approve or reject new members.
- Can verify payments, approve sandbox loans, record manual disbursements and verify loan repayments. Contribution rates, loan interest rates, receiving UPI configuration and role management are primary-only.
- Cannot appoint additional administrators.
- Cannot remove or take control of either primary administrator account.

Prevent an eighth administrator under concurrent requests. Show occupied and available positions, confirm and audit individual role changes, and immediately revoke affected sessions.

Provide a secure primary administrator bootstrap process without hardcoded passwords.

## 2. MEMBER REGISTRATION AND AUTHENTICATION

Registration fields:

- First name
- Last name
- Email
- Mobile number
- Password
- Confirm password
- Age and address where required, subject to data minimization

Registration workflow:

1. User submits registration.
2. User verifies email address.
3. Registration remains pending administrator approval.
4. Any administrator can approve or reject the registration.
5. Approved and verified users can access the member dashboard.

Implement login, logout, password reset, email verification, secure sessions, account suspension and role-based access control.

Prevent unauthorized access and duplicate registrations.

## 3. MEMBER PRIVACY

Each member must control which personal information other members can view.

Unset member-configurable fields default to All active members for new and existing accounts. Preserve explicit choices. Both owner and viewer must be active, verified and approved. Never share credentials or authentication secrets.

Members should be able to control visibility of:

- Monthly payment status
- Payment dates
- Total contributions
- Pending contributions
- Payment methods
- Loan details
- Loan repayments
- Transaction history
- Contact information

Support sharing selected information with specific members or all approved members.

Members can revoke sharing permissions.

Administrators can access information required for their authorized duties.

Members can view aggregate team financial information without accessing protected individual financial records.

Enforce privacy in backend APIs, reports, database queries and frontend pages.

## 4. MONTHLY CONTRIBUTION MANAGEMENT

Default contribution amount: INR 200 per eligible member per month.

Initial expected membership: approximately 15 members, but do not hardcode any membership limit.

Automatically create a new monthly contribution cycle on the first day of every month at midnight using Asia/Kolkata timezone.

Generate contribution obligations for eligible active members.

Calculate monthly and annual targets dynamically.

Administrators can change contribution amounts for future months.

Never overwrite historical contribution amounts or payment records.

Support:

- Paid contributions
- Pending contributions
- Partially paid contributions
- Previous unpaid months
- Actual payment dates
- Payment allocations

Members can select multiple pending months and pay them together.

Example:
One month = INR 200.
Two months = INR 400.
Three months = INR 600.

Prevent duplicate payments and duplicate monthly obligations.

## 5. AUTOMATED PAYMENT REMINDERS

Automatically send payment reminders on the following days of every month:

- 1st
- 5th
- 10th
- 15th
- 20th
- 25th
- 30th

Skip reminder dates missing from a month, including February 30.

Use Asia/Kolkata timezone.

Proposed reminder time: 9 AM IST, configurable by the administrator.

Send reminders only for unpaid or partially paid obligations.

If a member pays the full monthly contribution on the 2nd and payment is verified, do not send reminders on the 5th, 10th, 15th, 20th, 25th or 30th for that paid month.

Check the outstanding balance immediately before sending every reminder.

Apply this rule to online payments and administrator-recorded cash payments.

Implement:

- In-app notifications
- Email notifications
- Notification history
- Delivery status
- Retry handling
- Duplicate prevention
- Payment confirmation notifications

## 6. PAYMENT SYSTEM — TEAMPAY

Create a modular payment service named TeamPay.

Support:

- UPI QR code payments
- UPI intent links
- Compatible UPI applications
- Authorized bank API integration where available
- Approved payment provider integration such as Razorpay
- Direct bank transfers
- Hand-cash payments

All online collections should reach one designated verified bank account, either directly or through an approved payment provider's settlement process.

Do not assume that direct UPI payments provide free automatic verification.

Do not assume that open-source payment gateway software provides banking authorization.

Use a modular payment adapter architecture.

Automatically verify payments only through authenticated and authorized bank or payment provider APIs.

Implement authenticated webhook verification, payment status verification, amount verification, recipient verification, transaction reference validation, idempotency and reconciliation.

Never mark a payment successful solely because of:

- A frontend success message
- A payment screenshot
- A user-entered UTR number
- A UPI application callback

If automatic verification is unavailable, use administrator verification against actual bank transaction records.

Do not fabricate bank APIs or payment success responses.

Never collect UPI PINs, banking passwords or sensitive card details.

Keep unavailable live integrations disabled.

## 7. HAND-CASH PAYMENT MANAGEMENT

Authorized administrators must be able to record money received directly from members.

Manual payment form:

- Select member
- Select contribution month or multiple months
- Amount received
- Payment method
- Actual payment date
- Receipt reference
- Remarks

Payment methods must be clearly recorded:

- CASH
- UPI
- BANK_TRANSFER
- Other approved online methods

Record the administrator who entered and verified the payment.

Generate a unique receipt number.

After a verified cash payment:

- Update contribution status.
- Update the member's payment history.
- Update cash-in-hand balance.
- Update the financial ledger.
- Update the annual contribution register.
- Stop reminders for fully paid months.
- Notify the member.

Maintain separate cash and bank balances.

When collected cash is deposited into the designated bank account, record it as an internal cash-to-bank transfer.

Do not count cash deposits as new member contributions.

Use audited reversals for incorrect financial records rather than permanent deletion.

## 8. MEMBER DASHBOARD

Create a modern, professional, responsive dashboard.

Sidebar:

- Overview
- Members
- My Payments
- My History
- Loans
- Voting
- My Profile
- Notifications
- Privacy Settings
- Logout

Overview financial cards:

1. Current month total collections
2. Yearly total collections
3. Current month pending amount
4. Yearly pending amount
5. Interest received
6. Outstanding loan principal
7. Pending interest
8. Available fund balance

Member profile should display:

- Personal information
- My transactions
- Total amount paid
- Pending amount
- My loans
- Pending loans
- Completed loans
- Privacy settings

## 9. ADMIN DASHBOARD

Provide:

- Financial overview
- Member approvals
- Member management
- Administrator permissions
- Monthly contribution management
- Payment records
- Manual cash payment entry
- Bank account configuration
- Cash deposits
- Expenses
- Loan management
- Voting management
- Financial ledger
- Reports
- Excel register
- Historical data import
- Notifications
- Audit logs
- System settings

Include charts, searchable tables, date filters, payment method filters, responsive layouts and clear financial summaries.

## 10. LOAN REQUESTS AND VOTING

Members can request loans from the available team fund.

Loan request information:

- Requested amount
- Purpose
- Requested duration
- Nonbinding preference for Monthly Interest Payment, Full Repayment or Flexible Repayment

Notify eligible members and administrators when a loan poll opens.

Support:

- Approve vote
- Reject vote
- One vote per eligible member
- Voting deadlines
- Configurable approval threshold
- Borrower exclusion from voting
- Controlled disclosure of loan information to voters

Require successful voting and authorized administrator approval before disbursement.

Check available liquid funds before disbursement.

Prevent duplicate disbursements and unauthorized loans.

The final voting threshold and eligible borrower categories require owner confirmation.

## 11. LOAN AND INTEREST MANAGEMENT

Maintain:

- Borrower details
- Principal amount
- Loan disbursement date
- Interest rate
- Interest calculation method
- Due date
- Repayment history
- Outstanding principal
- Pending interest
- Loan status

Support partial repayments.

Track principal repayment and interest repayment separately.

Provide overdue loan tracking and borrower-wise reports.

Do not treat outstanding loan principal as available cash.

Interest methods must be configurable after the owner confirms the business rules.

Do not enable live lending until applicable Indian legal, regulatory and banking requirements have been confirmed.

## 12. EXPENSE MANAGEMENT

Administrators can record expenses.

Expense details:

- Expense title
- Description
- Amount
- Date
- Category
- Payment method
- Receipt attachment
- Recording administrator

Maintain expense history and audit trails.

Validate receipt uploads securely.

Use audited corrections instead of permanent deletion.

## 13. FINANCIAL LEDGER AND BANK RECONCILIATION

Implement double-entry accounting.

Track:

- Verified member contributions
- Hand-cash collections
- Bank collections
- Unsettled gateway funds
- Cash-to-bank deposits
- Loan disbursements
- Principal recoveries
- Interest income
- Expenses
- Payment fees
- Refunds
- Settlements

Maintain separate ledger accounts for cash, bank, gateway clearing, loan receivables, income and expenses.

Calculate available liquid funds from verified financial transactions.

Bank settlements and internal transfers must not count as new income.

Prevent duplicate financial entries.

Support bank reconciliation and unmatched transaction investigation.

Use Decimal or integer minor units for monetary calculations. Never use floating-point arithmetic for money.

Use atomic database transactions, appropriate locking and database constraints.

## 14. EXCEL CONTRIBUTION REGISTER

Create an annual Excel-style contribution register.

Rows represent members.

Columns represent January through December.

Display:

- Actual payment dates
- Payment methods
- Paid or pending status
- Monthly collection totals
- Annual collection totals
- Individual contribution totals
- Pending amounts
- Clearance status

Support filtering by year.

Administrators can import historical Excel records containing member details, previous contributions, loans, interest and repayments.

Historical import workflow:

- Upload
- Validate
- Detect duplicates
- Preview
- Administrator confirmation
- Import
- Audit history

Never silently overwrite existing financial records.

## 15. REPORTS AND ANALYTICS

Generate downloadable PDF and Excel reports.

Reports include:

- Monthly contribution report
- Annual contribution report
- Member-wise payment report
- Pending contribution report
- Cash collection report
- Online payment report
- Expense report
- Loan report
- Interest report
- Borrower-wise report
- Financial ledger report
- Bank reconciliation report
- Fund balance report

Apply role permissions and member privacy restrictions to all reports.

## 16. SECURITY REQUIREMENTS

Implement:

- Secure password hashing
- JWT or secure token-based sessions
- Role-based access control
- Email verification
- Rate limiting
- Input validation
- SQL injection prevention
- XSS protection
- CSRF protection where applicable
- Secure file uploads
- Audit logs
- Database constraints
- Payment idempotency
- Secure webhook verification
- Environment-based secret management
- Database backups and recovery planning

Never hardcode secrets or real banking credentials.

Do not commit .env files, virtual environments, credentials, database dumps, private receipts or sensitive member information to Git.

## 17. DEVELOPMENT ROADMAP

Follow these phases in order:

Phase 1: Project architecture and database schema.
Phase 2: Database setup and migrations.
Phase 3: Authentication and authorization.
Phase 4: Member management.
Phase 5: Admin and member dashboards.
Phase 6: Monthly contribution management.
Phase 7: Payment integration.
Phase 8: Expense management.
Phase 9: Loan and lending management.
Phase 10: Financial ledger and settlement reconciliation.
Phase 11: Automated reminders and notifications.
Phase 12: Excel register and historical import.
Phase 13: Reports and analytics.
Phase 14: Security and integration testing.
Phase 15: Online deployment.

Work one phase at a time.

## UNRESOLVED BUSINESS DECISIONS

Document these questions without silently deciding them:

- Whether administrators also pay monthly contributions.
- Whether newly approved members pay for the current month or begin next month.
- Live lending authorization remains outstanding. The approved local simulation allows only active, verified and approved members including administrators, with one open request or loan each. Limits are ₹500 through liquid funds, 7 days through 12 calendar months. Recheck liquidity at approval and disbursement.
- Freeze eligible non-borrowers at submission. Voting approval requires at least 50% of the full nonempty electorate and a final administrator decision after 24 hours. Either non-borrowing administrator may instead confirm direct approval of a pending sandbox request with a reason, regardless of vote count or timing. Both paths enforce eligibility, limits and liquidity.
- Preserve legacy agreements. For new sandbox loans use the anniversary calculation in ARCHITECTURE.md, fixed principal maturity, interest-only payments oldest first, full settlement or all interest plus selected principal. In-app reminders start three days before due and one day after if overdue.
- Contribution activity is separate from account access and administrator roles. After 12 calendar months without positive net verified contributions mark a member inactive in the directory. Approval, verified advances and their allocated months count. Protect phone and activity with contact and payment status privacy respectively.
- Permit immediate settlement. New agreements charge at least seven days of interest on each principal portion repaid early. Preserve existing agreements. Compute dates from the original disbursement in IST, allow future estimates only and post against an independently verified matching payment date.
- Final receiving bank account and authorized payment verification provider.
- Applicable legal and regulatory requirements.

## Cash collection and deposits

Members can report cash paid to a current administrator. Another person with current administrator authority must verify physical receipt or reject with a reason. All current administrators may record confirmed deposits to the designated receiving account. Show reserved credit separately from issued obligations and retain the original receipt through allocation.

## Historical records and donations — requested scope, pending implementation

From September 2025, link history only to website accounts with verified email, administrator approval and evidence of a successful login. Keep registration, approval, login and actual joining dates distinct. External and anonymous donors need no account. Members can read only permitted finalized history. Administrative changes require server authorization, preview, confirmation and audited correction.

Track eligible membership periods and confirmed monthly rates (₹200 proposed), partial and advance payments, original loan agreements, explicit principal and interest splits, expenses, donations and categorized other income. Support calendar and September–August registers, mapped XLSX previews, private evidence, receipts, reconciliation and filtered reports. Missing dates, blank cells, returned-loan notes and unknown methods require review. Never infer payment or destination.

Keep historical dues separate from January 2027 automation. Suppress import notifications and reminders. Preserve reserved advances, existing payments, dashboard ordering, privacy and disabled lending. Require primary authorization for opening balances and material adjustments.

Owner decision for this phase — only primary administrators may manage historical records, donations and other income. The local MySQL 8.0.32 exception does not apply. Verify supported patched MySQL before backend work.

The owner approved session-checked history procedures only, plus a read-only monthly eligibility result for scheduled issuance. Each primary administrator can set the last eligible month explicitly for each period. The new MySQL 8.4 instance replaces the legacy exception for this workflow.

## Historical workspace usability

Primary administrators use responsive tabs, searchable members, dated eligibility milestones, conditional membership fields, record selectors and editable contribution cells. Use rupee amounts at the interface, integer paise in the ledger and IST for displayed timestamps. Source identifiers are generated on the server. Finalization continues to require confirmation and password verification.

## Member overview and login

Display the configured team name, original devotional banner with full name and IST date, unchanged eleven financial cards, monthly and annual contribution progress, full-payment counts by month, and up to two eligible champions in that order. Advance detail stays on payment and history pages and the administration dashboard. Joining-date sharing is opt-in. Only primary administrators may change the team name. Use actual completion times where available and ascending member number for ties or same-day uncertainty.

Renew active sessions for 30 days. Retain short-lived access, signed CSRF checks, persistent Secure and HttpOnly cookies, server revocation, rotating refresh credentials, stored-procedure validation and sensitive-operation reauthentication.

## Member payments and Annual Reports

My Payments starts with the IST calendar year. Months begin in September 2025. Show the selected share, original total and reserved advance separately. Filter advances by original payment date. My History groups original transactions by month, newest first, with search, filters and 20 entries per page. Never count claims or reversals as new contributions. Private receipts and UPI proofs require authorization on every request.

Annual Reports retains /register-year. Show eligible finalized periods even before website registration. Keep unavailable historical information distinct from pending dues. The selected year and report permissions apply to both exports.

## Member experience and privacy

Offer Male, Female, Other and Prefer not to say on registration and the private profile. Female, Other and Prefer not to say registrations start with private sharing rules for every existing field. Retain normal defaults for Male and compatibility with unspecified legacy accounts. Never infer gender or change sharing rules during profile edits.

Keep TeamPay selections across years within each payment workflow. Use only backend-authorized choices. Preserve the 11 original Overview metrics and integrate lifetime donation, other income and combined income cards in the same grid. The last row pairs double-width combined income and Available Balance. Display original payment dates, signed allocations and completion dates in the authorized annual register and downloads.

My Loans presents private finalized historical agreements separately from actionable simulated loans. Show principal progress, net interest received, pending interest and recorded dates without estimating missing historical terms.

## Administrator workspace

Only primary administrators may select or switch workspaces. In Member mode restrict every route to personal access and normal directory privacy, including direct downloads, sandbox actions and exports. Preserve underlying contribution eligibility and password confirmation. Cross-member payment and history selection requires primary Administrator mode. Preserve additional administrator permissions. Group fund transactions by journal, retaining original accounting signs in storage and showing transfer direction separately from income.

## Revision 0014 local update

Primary administrators review membership periods and dated contributions from September 2025 through December 2026. Expected loan totals require documented interest. Unknown repayment splits need reconciliation. Primary administrators switch to Member for personal actions. Additional administrators retain existing personal access. All current administrators can handle queries from other members.

## Historical loan receipts

Historical loan payments come from linked, unreversed repayments. Keep expected repayment separate. Preserve verified agreement amounts and leave unverified interest unassessed when the nonzero rate basis is unknown.

Release at 0014 requires Linux role isolation, certificate renewal, key recovery and owner-bound evidence reconciliation on disposable infrastructure before cutover. Preserve DPAPI originals.

Direct historical membership saves derive eligibility from membership dates. New periods start in the joining month at the existing default rate. Retain recorded rates and explicit eligibility limits on corrections. Closing an open period defaults to today's India date and current month while retaining earlier explicit contribution limits. Historical status does not change account access.

Authenticated primary administrators save historical memberships and finalize reviewed historical entries without another password prompt. Reversals still require the current password, including mixed batches.
