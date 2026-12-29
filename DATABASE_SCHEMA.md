# TeamFund logical schema

The [temporary local MySQL 8.0.32 exception](MYSQL_LOCAL.md) changes only the local target. Keep all constraints, transaction rules and production patch requirements. Apply reviewed revisions to the disposable test schema first after approval.

Proposal for one fund on patched MySQL, InnoDB, utf8mb4 and strict mode. Every table includes **id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY**. All other columns are NOT NULL unless marked NULL. An arrow specifies a foreign key with RESTRICT on delete and update. U and I mean unique and ordinary B-tree indexes in listed column order. Reuse left prefixes for FK indexes. Use binary comparison for identifiers from providers and digests. Normalize emails and mobile numbers before uniqueness checks. Composite keys with NULL do not guarantee deduplication, so enforce the conditional rules below.

DATETIME(6) stores UTC instants. DATE uses the Kolkata business calendar. Monetary BIGINT values are INR paise. Rate units, rounding and calculation inputs belong in versioned loan terms. JSON holds validated snapshots, never authority for account balances or role grants. All entity references in diagrams correspond to foreign keys, including references across sections.

## Scope review

Alembic revision 0001 covers users, admin_slots, admin_grants, audit_events and settings. Revision 0002 adds profiles, tokens, sessions and the updatable secondary_slots view with a check option restricted to slot 2. Revision 0007 expands the view to slots 2–7 and the table to 1–7. Privileged writes lock the acting user, session and administrator slot. Runtime cannot insert into admin_slots directly. The offline bootstrap alone claims slot 1. Revision 0009 reserves slot 8 for the second primary via the insert-only second_primary view. The existing delete view excludes both primary slots. Unique slot and user keys enforce the cap.

These 51 tables describe the full product. Introduce them with the feature that needs them and its dependencies. Use derived queries for balances, arrears, dashboards and registers. Avoid duplicate summary tables.

| Group | Reason for separation | When to defer or simplify |
|---|---|---|
| Identity and privacy (10) | Administrator slots enforce the cap independently of grants. One-use tokens and revocable sessions have different lifetimes. Rules and recipients support per-field sharing. Audit records preserve change history separately from current settings. | Defer profiles until optional personal fields are justified. Keep settings limited to confirmed configurable values. |
| Collections (12) | Rates, cycles and obligations preserve historical dues. Account history survives changes to the single destination. Requests capture intent while receipts and allocations establish actual payment. Refund splits preserve month-level balances. | Defer provider events until an adapter needs them. Refund allocation detail is necessary for partial multi-month refunds. |
| Ledger (11) | Accounts, journals and lines enforce accounting boundaries. Deposits and settlements have different evidence. Settlement items and bank matches handle split amounts. Expenses reference private attachments. | Add investigations when staff need ownership and case history. Defer gateway settlement tables until gateway support. |
| Lending (9) | Requests, fixed voter lists, ballots and approvals preserve separate decisions. Disbursements, charges and repayments have separate financial effects. | If borrowers must be members, consider a direct member FK instead of borrowers before implementing loans. Interest charges depend on the confirmed method. |
| Operations (9) | Command retries and job leases have different identities. Notifications, channel state and delivery attempts separate content from retry history. Import batches, rows and links support preview and traceability. | Add report_jobs only for queued or retained exports. Synchronous downloads can stream authorized queries. |

## Identity and privacy

| Table | Columns beyond id | Unique keys and indexes |
|---|---|---|
| **users** | `first` VARCHAR(191)<br>`last` VARCHAR(191)<br>`email` VARCHAR(191)<br>`mobile` VARCHAR(191)<br>`password_hash` VARCHAR(191)<br>`state` VARCHAR(64)<br>`verified_at` DATETIME(6) NULL<br>`decided_by` BIGINT UNSIGNED → users.id NULL<br>`decided_at` DATETIME(6) NULL<br>`created_at` DATETIME(6) | U(email)<br>U(mobile)<br>I(decided_by)<br>I(state,created_at) |
| **profiles** | `user_id` BIGINT UNSIGNED → users.id<br>`age` SMALLINT UNSIGNED NULL<br>`address` TEXT NULL | U(user_id) |
| **admin_slots** | `slot` TINYINT UNSIGNED<br>`user_id` BIGINT UNSIGNED → users.id<br>`appointed_by` BIGINT UNSIGNED → users.id NULL<br>`appointed_at` DATETIME(6) | U(slot)<br>U(user_id)<br>I(appointed_by) |
| **admin_grants** | `secondary_slot` BIGINT UNSIGNED → admin_slots.id<br>`permission` VARCHAR(64)<br>`granted_by` BIGINT UNSIGNED → users.id<br>`granted_at` DATETIME(6) | U(secondary_slot,permission)<br>I(granted_by) |
| **tokens** | `user_id` BIGINT UNSIGNED → users.id<br>`purpose` VARCHAR(64)<br>`digest` CHAR(64)<br>`expires_at` DATETIME(6)<br>`consumed_at` DATETIME(6) NULL | U(digest)<br>I(user_id,purpose) |
| **sessions** | `user_id` BIGINT UNSIGNED → users.id<br>`jwt_id` CHAR(64)<br>`refresh_digest` CHAR(64)<br>`expires_at` DATETIME(6)<br>`revoked_at` DATETIME(6) NULL | U(jwt_id)<br>U(refresh_digest)<br>I(user_id,expires_at) |
| **privacy_rules** | `owner` BIGINT UNSIGNED → users.id<br>`field` VARCHAR(64)<br>`audience` VARCHAR(64) | U(owner,field) |
| **privacy_recipients** | `rule_id` BIGINT UNSIGNED → privacy_rules.id<br>`viewer` BIGINT UNSIGNED → users.id | U(rule_id,viewer)<br>I(viewer) |
| **audit_events** | `actor` BIGINT UNSIGNED → users.id NULL<br>`action` VARCHAR(64)<br>`entity` VARCHAR(64)<br>`entity_id` BIGINT UNSIGNED NULL<br>`request_key` VARCHAR(191)<br>`changes` JSON<br>`occurred_at` DATETIME(6) | I(entity,entity_id)<br>I(actor,occurred_at) |
| **settings** | `name` VARCHAR(64)<br>`value` JSON<br>`updated_by` BIGINT UNSIGNED → users.id<br>`updated_at` DATETIME(6) | U(name)<br>I(updated_by) |

```mermaid
erDiagram
  users |o--o{ users : "decided_by"
  users ||--o| profiles : "user_id"
  users ||--o| admin_slots : "user_id"
  users |o--o{ admin_slots : "appointed_by"
  admin_slots ||--o{ admin_grants : "secondary_slot"
  users ||--o{ admin_grants : "granted_by"
  users ||--o{ tokens : "user_id"
  users ||--o{ sessions : "user_id"
  users ||--o{ privacy_rules : "owner"
  privacy_rules ||--o{ privacy_recipients : "rule_id"
  users ||--o{ privacy_recipients : "viewer"
  users |o--o{ audit_events : "actor"
  users ||--o{ settings : "updated_by"
```

## Contributions and TeamPay

| Table | Columns beyond id | Unique keys and indexes |
|---|---|---|
| **rates** | `effective_month` DATE<br>`amount` BIGINT<br>`set_by` BIGINT UNSIGNED → users.id<br>`created_at` DATETIME(6) | U(effective_month)<br>I(set_by) |
| **cycles** | `month` DATE<br>`rate_id` BIGINT UNSIGNED → rates.id<br>`created_at` DATETIME(6) | U(month)<br>I(rate_id) |
| **obligations** | `cycle_id` BIGINT UNSIGNED → cycles.id<br>`member` BIGINT UNSIGNED → users.id<br>`due` BIGINT | U(cycle_id,member)<br>I(member,cycle_id) |
| **bank_accounts** | `encrypted_details` TEXT<br>`fingerprint` CHAR(64)<br>`verified_by` BIGINT UNSIGNED → users.id NULL<br>`verified_at` DATETIME(6) NULL | U(fingerprint)<br>I(verified_by) |
| **receiving_account** | `singleton` TINYINT UNSIGNED<br>`account_id` BIGINT UNSIGNED → bank_accounts.id<br>`changed_by` BIGINT UNSIGNED → users.id<br>`changed_at` DATETIME(6) | U(singleton)<br>I(account_id)<br>I(changed_by) |
| **payments** | `member` BIGINT UNSIGNED → users.id NULL<br>`borrower_id` BIGINT UNSIGNED → borrowers.id NULL<br>`amount` BIGINT<br>`method` VARCHAR(64)<br>`purpose` VARCHAR(64)<br>`state` VARCHAR(64)<br>`account_id` BIGINT UNSIGNED → bank_accounts.id NULL<br>`provider` VARCHAR(64) NULL<br>`external_ref` VARCHAR(191) NULL<br>`paid_at` DATETIME(6) NULL<br>`entered_by` BIGINT UNSIGNED → users.id<br>`receipt_ref` VARCHAR(191) NULL<br>`remarks` TEXT NULL<br>`created_at` DATETIME(6) | U(provider,external_ref)<br>I(borrower_id)<br>I(account_id)<br>I(entered_by)<br>I(member,state)<br>I(state,created_at) |
| **payment_requests** | `payment_id` BIGINT UNSIGNED → payments.id<br>`obligation_id` BIGINT UNSIGNED → obligations.id<br>`amount` BIGINT | U(payment_id,obligation_id)<br>I(obligation_id) |
| **provider_events** | `provider` VARCHAR(64)<br>`event_key` VARCHAR(191)<br>`payment_id` BIGINT UNSIGNED → payments.id NULL<br>`payload_hash` CHAR(64)<br>`authenticated_at` DATETIME(6)<br>`state` VARCHAR(64) | U(provider,event_key)<br>I(payment_id)<br>I(state,authenticated_at) |
| **receipts** | `payment_id` BIGINT UNSIGNED → payments.id<br>`number` VARCHAR(191)<br>`verifier` BIGINT UNSIGNED → users.id NULL<br>`verification_mode` VARCHAR(64)<br>`evidence_ref` VARCHAR(191)<br>`verified_at` DATETIME(6)<br>`journal_id` BIGINT UNSIGNED → journals.id | U(payment_id)<br>U(number)<br>U(journal_id)<br>I(verifier)<br>I(verified_at) |
| **allocations** | `receipt_id` BIGINT UNSIGNED → receipts.id<br>`obligation_id` BIGINT UNSIGNED → obligations.id<br>`amount` BIGINT | U(receipt_id,obligation_id)<br>I(obligation_id) |
| **refunds** | `receipt_id` BIGINT UNSIGNED → receipts.id<br>`amount` BIGINT<br>`reason` TEXT<br>`authorized_by` BIGINT UNSIGNED → users.id<br>`reference` VARCHAR(191)<br>`journal_id` BIGINT UNSIGNED → journals.id<br>`created_at` DATETIME(6) | U(reference)<br>U(journal_id)<br>I(receipt_id)<br>I(authorized_by) |
| **refund_allocations** | `refund_id` BIGINT UNSIGNED → refunds.id<br>`allocation_id` BIGINT UNSIGNED → allocations.id<br>`amount` BIGINT | U(refund_id,allocation_id)<br>I(allocation_id) |

```mermaid
erDiagram
  users ||--o{ rates : "set_by"
  rates ||--o{ cycles : "rate_id"
  cycles ||--o{ obligations : "cycle_id"
  users ||--o{ obligations : "member"
  users |o--o{ bank_accounts : "verified_by"
  bank_accounts ||--o{ receiving_account : "account_id"
  users ||--o{ receiving_account : "changed_by"
  users |o--o{ payments : "member"
  borrowers |o--o{ payments : "borrower_id"
  bank_accounts |o--o{ payments : "account_id"
  users ||--o{ payments : "entered_by"
  payments ||--o{ payment_requests : "payment_id"
  obligations ||--o{ payment_requests : "obligation_id"
  payments |o--o{ provider_events : "payment_id"
  payments ||--o| receipts : "payment_id"
  users |o--o{ receipts : "verifier"
  journals ||--o| receipts : "journal_id"
  receipts ||--o{ allocations : "receipt_id"
  obligations ||--o{ allocations : "obligation_id"
  receipts ||--o{ refunds : "receipt_id"
  users ||--o{ refunds : "authorized_by"
  journals ||--o| refunds : "journal_id"
  refunds ||--o{ refund_allocations : "refund_id"
  allocations ||--o{ refund_allocations : "allocation_id"
```

## Ledger and reconciliation

| Table | Columns beyond id | Unique keys and indexes |
|---|---|---|
| **accounts** | `code` VARCHAR(64)<br>`name` VARCHAR(191)<br>`kind` VARCHAR(64)<br>`bank_id` BIGINT UNSIGNED → bank_accounts.id NULL | U(code)<br>I(bank_id)<br>I(kind) |
| **journals** | `source_kind` VARCHAR(64)<br>`source_ref` VARCHAR(191)<br>`event_key` VARCHAR(191)<br>`reversal_of` BIGINT UNSIGNED → journals.id NULL<br>`reason` TEXT NULL<br>`posted_by` BIGINT UNSIGNED → users.id NULL<br>`posted_at` DATETIME(6)<br>`business_date` DATE | U(event_key)<br>U(reversal_of)<br>U(source_kind,source_ref)<br>I(posted_by)<br>I(business_date) |
| **lines** | `journal_id` BIGINT UNSIGNED → journals.id<br>`line_no` SMALLINT UNSIGNED<br>`account_id` BIGINT UNSIGNED → accounts.id<br>`side` TINYINT UNSIGNED<br>`amount` BIGINT | U(journal_id,line_no)<br>I(account_id,journal_id) |
| **deposits** | `bank_id` BIGINT UNSIGNED → bank_accounts.id<br>`amount` BIGINT<br>`reference` VARCHAR(191)<br>`deposited_on` DATE<br>`recorded_by` BIGINT UNSIGNED → users.id<br>`journal_id` BIGINT UNSIGNED → journals.id | U(journal_id)<br>U(bank_id,reference)<br>I(recorded_by) |
| **settlements** | `provider` VARCHAR(64)<br>`reference` VARCHAR(191)<br>`bank_id` BIGINT UNSIGNED → bank_accounts.id<br>`gross` BIGINT<br>`fee` BIGINT<br>`settled_at` DATETIME(6)<br>`journal_id` BIGINT UNSIGNED → journals.id | U(journal_id)<br>U(provider,reference)<br>I(bank_id) |
| **settlement_items** | `settlement_id` BIGINT UNSIGNED → settlements.id<br>`receipt_id` BIGINT UNSIGNED → receipts.id<br>`amount` BIGINT | U(settlement_id,receipt_id)<br>I(receipt_id) |
| **bank_entries** | `bank_id` BIGINT UNSIGNED → bank_accounts.id<br>`reference` VARCHAR(191)<br>`booked_on` DATE<br>`side` TINYINT UNSIGNED<br>`amount` BIGINT<br>`state` VARCHAR(64) | U(bank_id,reference)<br>I(state,booked_on) |
| **bank_matches** | `entry_id` BIGINT UNSIGNED → bank_entries.id<br>`line_id` BIGINT UNSIGNED → lines.id<br>`amount` BIGINT<br>`matched_by` BIGINT UNSIGNED → users.id<br>`matched_at` DATETIME(6) | U(entry_id,line_id)<br>I(line_id)<br>I(matched_by) |
| **investigations** | `entry_id` BIGINT UNSIGNED → bank_entries.id<br>`owner` BIGINT UNSIGNED → users.id<br>`notes` TEXT<br>`state` VARCHAR(64)<br>`opened_at` DATETIME(6)<br>`closed_at` DATETIME(6) NULL | I(entry_id)<br>I(owner)<br>I(state,opened_at) |
| **attachments** | `storage_key` VARCHAR(191)<br>`original_name` VARCHAR(191)<br>`mime` VARCHAR(191)<br>`size_bytes` BIGINT UNSIGNED<br>`digest` CHAR(64)<br>`scan_state` VARCHAR(64)<br>`uploaded_by` BIGINT UNSIGNED → users.id<br>`created_at` DATETIME(6) | U(storage_key)<br>I(uploaded_by)<br>I(digest) |
| **expenses** | `title` VARCHAR(191)<br>`description` TEXT<br>`category` VARCHAR(64)<br>`amount` BIGINT<br>`spent_on` DATE<br>`method` VARCHAR(64)<br>`attachment_id` BIGINT UNSIGNED → attachments.id NULL<br>`recorded_by` BIGINT UNSIGNED → users.id<br>`journal_id` BIGINT UNSIGNED → journals.id | U(journal_id)<br>I(attachment_id)<br>I(recorded_by)<br>I(spent_on,category) |

```mermaid
erDiagram
  bank_accounts |o--o{ accounts : "bank_id"
  journals |o--o| journals : "reversal_of"
  users |o--o{ journals : "posted_by"
  journals ||--o{ lines : "journal_id"
  accounts ||--o{ lines : "account_id"
  bank_accounts ||--o{ deposits : "bank_id"
  users ||--o{ deposits : "recorded_by"
  journals ||--o| deposits : "journal_id"
  bank_accounts ||--o{ settlements : "bank_id"
  journals ||--o| settlements : "journal_id"
  settlements ||--o{ settlement_items : "settlement_id"
  receipts ||--o{ settlement_items : "receipt_id"
  bank_accounts ||--o{ bank_entries : "bank_id"
  bank_entries ||--o{ bank_matches : "entry_id"
  lines ||--o{ bank_matches : "line_id"
  users ||--o{ bank_matches : "matched_by"
  bank_entries ||--o{ investigations : "entry_id"
  users ||--o{ investigations : "owner"
  users ||--o{ attachments : "uploaded_by"
  attachments |o--o{ expenses : "attachment_id"
  users ||--o{ expenses : "recorded_by"
  journals ||--o| expenses : "journal_id"
```

## Loans and voting

| Table | Columns beyond id | Unique keys and indexes |
|---|---|---|
| **borrowers** | `member` BIGINT UNSIGNED → users.id NULL<br>`external_profile` TEXT NULL | U(member) |
| **loan_requests** | `borrower_id` BIGINT UNSIGNED → borrowers.id<br>`amount` BIGINT<br>`purpose` TEXT<br>`duration_months` SMALLINT UNSIGNED<br>`proposal` TEXT<br>`state` VARCHAR(64)<br>`created_by` BIGINT UNSIGNED → users.id<br>`created_at` DATETIME(6) | I(borrower_id)<br>I(created_by)<br>I(state,created_at) |
| **polls** | `request_id` BIGINT UNSIGNED → loan_requests.id<br>`opens_at` DATETIME(6)<br>`closes_at` DATETIME(6)<br>`threshold_rule` JSON<br>`disclosure` JSON<br>`state` VARCHAR(64) | U(request_id)<br>I(state,closes_at) |
| **electorate** | `poll_id` BIGINT UNSIGNED → polls.id<br>`voter` BIGINT UNSIGNED → users.id | U(poll_id,voter)<br>I(voter) |
| **votes** | `eligibility_id` BIGINT UNSIGNED → electorate.id<br>`choice` VARCHAR(64)<br>`voted_at` DATETIME(6) | U(eligibility_id) |
| **loan_approvals** | `request_id` BIGINT UNSIGNED → loan_requests.id<br>`decided_by` BIGINT UNSIGNED → users.id<br>`decision` VARCHAR(64)<br>`decided_at` DATETIME(6) | U(request_id)<br>I(decided_by) |
| **loans** | `approval_id` BIGINT UNSIGNED → loan_approvals.id<br>`principal` BIGINT<br>`rate` DECIMAL(12,8)<br>`method` VARCHAR(64)<br>`terms` JSON<br>`disbursed_on` DATE<br>`due_on` DATE<br>`state` VARCHAR(64)<br>`journal_id` BIGINT UNSIGNED → journals.id | U(approval_id)<br>U(journal_id)<br>I(state,due_on) |
| **interest_charges** | `loan_id` BIGINT UNSIGNED → loans.id<br>`period_start` DATE<br>`period_end` DATE<br>`amount` BIGINT<br>`calculation` JSON | U(loan_id,period_start,period_end) |
| **repayments** | `loan_id` BIGINT UNSIGNED → loans.id<br>`receipt_id` BIGINT UNSIGNED → receipts.id<br>`principal` BIGINT<br>`interest` BIGINT | U(receipt_id)<br>I(loan_id) |

```mermaid
erDiagram
  users |o--o| borrowers : "member"
  borrowers ||--o{ loan_requests : "borrower_id"
  users ||--o{ loan_requests : "created_by"
  loan_requests ||--o| polls : "request_id"
  polls ||--o{ electorate : "poll_id"
  users ||--o{ electorate : "voter"
  electorate ||--o| votes : "eligibility_id"
  loan_requests ||--o| loan_approvals : "request_id"
  users ||--o{ loan_approvals : "decided_by"
  loan_approvals ||--o| loans : "approval_id"
  journals ||--o| loans : "journal_id"
  loans ||--o{ interest_charges : "loan_id"
  loans ||--o{ repayments : "loan_id"
  receipts ||--o| repayments : "receipt_id"
```

## Operations and reporting

| Table | Columns beyond id | Unique keys and indexes |
|---|---|---|
| **command_keys** | `actor` BIGINT UNSIGNED → users.id<br>`action` VARCHAR(64)<br>`key_digest` CHAR(64)<br>`request_digest` CHAR(64)<br>`result_kind` VARCHAR(64)<br>`result_id` BIGINT UNSIGNED<br>`created_at` DATETIME(6) | U(actor,action,key_digest) |
| **job_runs** | `job` VARCHAR(64)<br>`occurrence` VARCHAR(191)<br>`state` VARCHAR(64)<br>`lease_until` DATETIME(6) NULL<br>`attempts` SMALLINT UNSIGNED | U(job,occurrence)<br>I(state,lease_until) |
| **notifications** | `recipient` BIGINT UNSIGNED → users.id<br>`kind` VARCHAR(64)<br>`dedupe_key` VARCHAR(191)<br>`obligation_id` BIGINT UNSIGNED → obligations.id NULL<br>`receipt_id` BIGINT UNSIGNED → receipts.id NULL<br>`poll_id` BIGINT UNSIGNED → polls.id NULL<br>`scheduled_at` DATETIME(6)<br>`read_at` DATETIME(6) NULL | U(dedupe_key)<br>I(obligation_id)<br>I(receipt_id)<br>I(poll_id)<br>I(recipient,scheduled_at) |
| **deliveries** | `notification_id` BIGINT UNSIGNED → notifications.id<br>`channel` VARCHAR(64)<br>`state` VARCHAR(64)<br>`next_attempt` DATETIME(6) NULL<br>`sent_at` DATETIME(6) NULL | U(notification_id,channel)<br>I(state,next_attempt) |
| **delivery_attempts** | `delivery_id` BIGINT UNSIGNED → deliveries.id<br>`attempt` SMALLINT UNSIGNED<br>`tried_at` DATETIME(6)<br>`result` VARCHAR(64)<br>`error_code` VARCHAR(64) NULL | U(delivery_id,attempt) |
| **import_batches** | `file_id` BIGINT UNSIGNED → attachments.id<br>`digest` CHAR(64)<br>`submitted_by` BIGINT UNSIGNED → users.id<br>`confirmed_by` BIGINT UNSIGNED → users.id NULL<br>`confirmed_at` DATETIME(6) NULL<br>`state` VARCHAR(64)<br>`created_at` DATETIME(6) | U(digest)<br>I(file_id)<br>I(submitted_by)<br>I(confirmed_by)<br>I(state,created_at) |
| **import_rows** | `batch_id` BIGINT UNSIGNED → import_batches.id<br>`sheet` VARCHAR(64)<br>`row_no` BIGINT UNSIGNED<br>`fingerprint` CHAR(64)<br>`data` JSON<br>`errors` JSON<br>`state` VARCHAR(64) | U(batch_id,sheet,row_no)<br>I(fingerprint) |
| **import_links** | `row_id` BIGINT UNSIGNED → import_rows.id<br>`target_kind` VARCHAR(64)<br>`target_id` BIGINT UNSIGNED<br>`business_key` VARCHAR(191) | U(business_key)<br>U(row_id,target_kind,target_id) |
| **report_jobs** | `requested_by` BIGINT UNSIGNED → users.id<br>`report_type` VARCHAR(64)<br>`filters` JSON<br>`format` VARCHAR(64)<br>`state` VARCHAR(64)<br>`file_id` BIGINT UNSIGNED → attachments.id NULL<br>`expires_at` DATETIME(6)<br>`created_at` DATETIME(6) | I(file_id)<br>I(requested_by,created_at) |

```mermaid
erDiagram
  users ||--o{ command_keys : "actor"
  users ||--o{ notifications : "recipient"
  obligations |o--o{ notifications : "obligation_id"
  receipts |o--o{ notifications : "receipt_id"
  polls |o--o{ notifications : "poll_id"
  notifications ||--o{ deliveries : "notification_id"
  deliveries ||--o{ delivery_attempts : "delivery_id"
  attachments ||--o{ import_batches : "file_id"
  users ||--o{ import_batches : "submitted_by"
  users |o--o{ import_batches : "confirmed_by"
  import_batches ||--o{ import_rows : "batch_id"
  import_rows ||--o{ import_links : "row_id"
  users ||--o{ report_jobs : "requested_by"
  attachments |o--o{ report_jobs : "file_id"
```

## Constraints and transaction boundaries

For user commands, insert command_keys in the same transaction as the result. A unique collision rolls back the competing transaction. Compare the canonical request digest and reauthorize access to the original typed result before replay. Use the audit target validation rules for result references. Background jobs and provider events use their own occurrence and event keys.

Apply row-local CHECKs and unique keys in MySQL. Cross-row assertions below require a single controlled writer transaction with SELECT FOR UPDATE, stable ascending lock order, retry on deadlock and rollback on failure. Ordinary CHECKs cannot enforce aggregate totals. Restrict grants to prevent direct writes bypassing posting or appointment routines.

### Identity

- CHECK admin_slots.slot BETWEEN 1 AND 7. Slot 1 is reserved for primary bootstrap. Only the authenticated primary can allocate or release slots 2–7 through secondary_slots. A unique slot and user prevent duplicate roles. The admin_grants.secondary_slot FK references the seat row ID. Delete delegated grants and revoke sessions on removal. Downgrade requires all positions above 2 to be vacant.
- Bootstrap uses a restricted offline transaction with a unique slot 1 insert. Runtime cannot bootstrap. Users have no membership quota. Lock a verified pending registration before deciding it. Either active slot holder can approve or reject without a grant. Set decided_by and decided_at once and audit the outcome. Deny all other secondary administrative operations unless explicitly granted. Exclude primary account control, appointments and grant management from the grant allowlist. Recheck the current slot and grants under lock on privileged writes. Rejection and suspension deny access. Tokens are single-use, expiring digests. Sessions are revocable.
- One rule per owner and field. Missing or PRIVATE denies peers. SELECTED requires a matching active approved recipient. Only the owner may update sharing. Revoke by deleting recipient links or setting PRIVATE and invalidate cached projections. ALL requires active approved viewers. Remove stale recipients on scope changes. Validate distinct owner and viewer. Restrict settings to schema-validated nonsecret keys.
- Audit and import target pairs and journal source pairs are typed logical references. Validate against a closed table mapping in the same transaction, prohibit target deletion and check for orphans during reconciliation. Record redacted before/after values, including policy changes.

### Collections

- CHECK first-of-month dates for rates and cycles, singleton = 1 for receiving_account, and positive monetary amounts except nonnegative fees and repayment components. Lock settings before changing future rates. Use latest effective rate at cycle opening and freeze each due amount. One cycle per month and one obligation per eligible member per cycle. Snapshot eligibility in the generated obligations and audit inclusion decisions.
- Contributions require member and no borrower_id. Loan repayments require borrower_id matching the loan. Verify identity against borrowers.member when applicable. CASH has no online destination. Online requests pin the then-verified destination and require provider namespace plus canonical external_ref before confirmation. For direct transfers use bank account identity as namespace. One bank credit cannot verify two payments. Use the same bank namespace and canonical reference across manual and API confirmation of a direct credit. For CASH require an immutable unique cash voucher reference in external_ref with provider set to the reserved CASH namespace before verification. Reuse that voucher across retries. Validate independent evidence against amount, currency, beneficiary and reference. Protect evidence as private data.
- Lock payment, then obligations. Require paid_at and exactly one verification mode, with verifier for manual confirmation and authenticated event or API evidence for automatic confirmation. Unique receipt and journal per payment. Match allocations to the same member and approved request amounts. Sum allocations to the full contribution receipt. Reject excess, duplicate or stale allocations. Repayment receipts have one repayment and no contribution allocations.
- For each obligation, net paid equals posted allocations less posted refund allocations, excluding reversed events. Enforce 0 ≤ net paid ≤ due. Refunds reference allocations of the same receipt and cannot exceed remaining credit. Reverse dependent refunds before reversing a receipt. Correct loan receipts through a full audited reversal and rebooking. Derive pending, partial and paid from net paid. No destructive edits.
- Register columns group by cycle month. Show all actual dates and methods, including split payments. Sum issued obligations for targets and subtract net paid for arrears. Label future estimates separately. Cash-flow reports group by actual event date. Never add both views together.

### Posting rules

Each journal has at least two lines, side 1 debit or 2 credit, strictly positive amounts and equal debit and credit sums. Enforce through a restricted posting routine accepting the complete entry, validating totals before insertion and denying subsequent line edits. Insert source, journal, lines, audit and notifications atomically. Compute source_ref before inserting the journal. Use payment ID for receipts, refund reference for refunds, bank ID with deposit reference for deposits, provider with settlement reference for settlements, approval ID for loans, and original journal ID for reversals. For expenses use a stable submission identifier issued once per form and retained across retries as the command key. Encode compound references unambiguously as fixed-length digests. Link each source back by unique journal_id and verify kind and reference in the same transaction. Omit zero-value lines. Never reuse event keys. Reversals swap all sides once, require a reason and actor and cannot reverse another reversal.

| Event | Debit | Credit |
|---|---|---|
| Verified contribution | Cash, bank or gateway clearing | Contribution fund |
| Cash deposit | Bank | Cash |
| Gateway settlement | Bank net and fee expense (omit zero components) | Gateway clearing gross |
| Loan disbursement | Loan receivable | Bank or cash |
| Repayment | Bank, clearing or cash | Loan receivable for principal and interest income for interest |
| Expense | Expense category | Cash or bank |
| Contribution refund | Contribution fund | Bank or cash |

Lock cash and bank account rows for liquidity changes. Available funds equal posted cash and bank net debits less any committed holds, excluding clearing and receivables. No holds are proposed before disbursement. Reject insufficient funds. Lock the affected clearing receipts. Settlement items must match the original provider and designated bank, sum to gross and cannot exceed unsettled receipt values. CHECK fee between zero and gross. Match statement and ledger lines by bank, direction, amount and reference. Cap cumulative matches on both sides. Partial and unmatched entries stay open for investigation. Matching never reposts income.

### Lending

- CHECK exactly one borrower identity (member or encrypted outside profile). Outside borrowers remain disabled. Require positive duration, opens_at before closes_at and frozen eligibility excluding the borrower. One ballot per electorate row, APPROVE or REJECT only, within the open interval. Serialize closing and casting on the poll. Evaluate frozen threshold only after owner confirmation.
- Require passed poll and affirmative authorized approval before disbursement. Lock approval and liquid accounts. Unique approval_id prevents repeat loans. Check principal against request, due date after disbursement and rate nonnegative. For each loan serialize nonoverlapping interest periods. Principal plus interest must equal receipt amount and be positive. Cap each component at its outstanding balance. Derive balances from unreversed disbursement, charges and recoveries. Reverse dependent records first. Flag overdue unpaid loans by business date.

### Operations

- Use one notification key per recipient, obligation and scheduled local date for reminders. Channel uniqueness belongs to deliveries. Use the scheduler dates in ARCHITECTURE.md. Lock obligations when verifying CASH or online receipts and cancel unsent deliveries for each fully covered obligation atomically. Recompute net due from committed postings immediately before every delivery or retry. Suppress zero balances and expose only delivered in-app reminders. Use occurrence and recipient-specific keys for retries. Claim expired leases under lock. Preserve each channel attempt. Cancel stale reminders before dispatch. Payment and poll alerts use separate keys.
- Restrict attachments to scanned private objects. Stage imports in isolated encrypted storage with retention limits. Confirm file digest and row fingerprints under lock, then apply through domain services with unique business keys. Preserve source links and redact audit data. Expire reports and reauthorize downloads. Dashboards, registers and statements are derived queries, not additional writable balances.

## Revision 0003 implementation notes

Privacy rules use private, selected and all. Missing rules for the nine configurable fields mean all active, verified and approved members. Explicit rules override this default. Recipients are replaced in the same transaction as the rule change. Contact sharing includes the member's name, email and phone. Age and address stay owner-only.

The singleton contribution_policy records explicit primary approval, start month and both eligibility choices. Effective rates, issued cycles and obligations are insert-only for runtime. Each cycle pins a rate and each obligation snapshots paise. Unique month and cycle/member keys prevent duplicate issuance.

verified_allocations is an empty, read-only interface for reporting verified splits by source and obligation. The web accounts cannot write it. Before any TeamPay writer, reconcile this interface with the canonical receipt, allocation, reversal and journal design above. No unverified payment can change a balance. Do not populate this table manually.

## Revision 0004 · synthetic finance

The sandbox uses a compact subset of the target design. payment_orders stores immutable member and obligation requests. journals stores the posting envelope and unique TF receipt identity, with immutable event and evidence keys. journal_lines holds signed paise by account. payment_splits stores signed obligation allocations and refund offsets. The reporting feed reads these together with the older read-only verified_allocations source. Never duplicate a source between the two. The primary user row serializes sandbox writes before any consistent read. The caller owns the transaction.

bank_entries links one statement record to one matching bank line. An expense stores a private plain text receipt inside its immutable journal details, with expense_reviews and linked reversals. loan_requests freezes terms and voter IDs, ballots enforces one choice per voter. Disbursement, term charges and repayments use separate event keys. finance_notices holds transactional in-app alerts. No live provider authentication, real banking credentials, external files, outside borrowers or real lending are supported. The full target schema remains a separate production requirement.

## Revision 0005 implementation

Append-only reminder_plans records approved calendar changes. deliveries deduplicates recipient, event and channel. Reminder keys encode obligation and local date. delivery_attempts stores each outcome. Existing finance_notices holds delivered in-app messages. A committed email handoff marker expires into manual review. A network handoff cannot be atomically recalled after payment.

import_batches holds a digest and encrypted normalized workbook preview with submitter and confirmation timestamps. import_rows indexes confirmed records by batch position, canonical fingerprint and source key. The encrypted preview is the immutable archive payload. No original file is served. Reports use synchronous authorization and in-memory generation without durable links. No new production or financial policy is activated.

## Email verification

Existing tokens store email-otp-v1 keyed SHA-256 digests bound to account, email, purpose and expiry. Each wrong guess inserts an already-consumed otp-fail marker referencing its challenge ID in the purpose field, with a random digest and a 15-minute accounting window. No attempted digits are retained. The account row serializes attempts, replacement and successful consumption. Reset tokens remain independent. This change requires no DDL or new grants.

## Cash reviews (0008)

cash_submissions links one immutable payment_orders snapshot to the named cash recipient, payment date and remarks. The web role can select and insert, with updates limited to status, reviewer, reviewed_at and reason. No delete. Downgrade requires an empty table. Approved claims reuse the unique journal order link. Deposit proof is encrypted in journal metadata.

## Historical records design review at 0009

Use users.created_at, verified_at and approval evidence separately. Successful website login is evidenced by audit_events with action login, entity users and actor equal to entity_id. Use the earliest qualifying event after verification and approval. Expiring sessions cannot establish first login. Preserve journals.business_date separately from posted_at.

Existing import_batches and import_rows store encrypted evidence and duplicate keys. Confirmation alone establishes neither an identity link nor a posted allocation. Membership periods, reviewed mappings, original loan terms, repayment splits and journal links still require a reviewed persistence design. No DDL applied in this review.

## Implemented historical data model

Revision 0010 adds historical_records with immutable unique source IDs, an optional unique journal link, actor, member, UTC entry time and encrypted original values. The historical_logins view derives first successful login after verification and approval. Encrypted import_batches hold reviewed draft content, actor and digest. Audit events and linked reverse or replacement records preserve prior values. Journal lines use separate donations, other_income, opening and unallocated accounts.

Revision 0011 projects contribution eligibility into historical_periods. A period references a history source and member with inclusive start and last months. A cancellation links to its original period. The cycle procedure returns only eligibility. No direct runtime grants are required on these objects. Populated history requires protected restore planning before downgrade.

## History interface at 0011

No schema, grants or routine changes. Encrypted record payloads may include an attachment digest. On the Windows launcher, encrypted files are stored below %LOCALAPPDATA%\TeamFund\HistoryEvidence in separate schema directories. Recovery requires both the evidence directory and the original DPAPI context.

## Revision 0012

The singleton member_overview stores team_name and the historical summary. Web identities have no table access. Session-checked overview_read returns the name and aggregate months. overview_dates applies contact, status and opt-in joined sharing. overview_champions returns up to two qualifying names for the current IST month. overview_name and overview_publish require a primary seat. Team-name changes write an audit event. No financial or session table was altered. A downgrade drops the derived summary and configured team name. Preserve a backup before downgrade.

## Member payment views

The member payment, history and annual reporting changes read revision 0012. No new tables, grants, procedures or data conversion are required.

## Revision 0013

Add nullable profiles.gender VARCHAR(24) without a backfill. The application validates the four choices. Existing profile privileges are extended only with UPDATE(gender) on each matching web identity. No changes to financial tables or session-checked procedures. Downgrade only on an empty test column or after preserving new profile data.

## Revision 0014 local update

Add member_queries for ownership, subject, category and status, query_messages for immutable messages and query_reads for the latest message per unique thread and reader. Grant each web identity SELECT and INSERT on these three tables in its own schema and UPDATE only on member_queries(status,updated_at) and query_reads(latest). No financial DDL. Downgrade only online on empty disposable test tables.
