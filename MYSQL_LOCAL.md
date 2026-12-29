# TeamFund local MySQL operations

**Administrator migration.** Both local schemas are at 0009. The secondary_slots view allows only slots 2–7 with an appointer. Both web identities have scoped access to identity tables, insert-only auditing and read-only base administrator slots. Runtime grants allow insert and delete via secondary_slots and insert only via second_primary for slot 8. The locked migration identities retain the underlying slot privileges required as view definers. Do not remove or rename the definers without a reviewed view migration. Temporary DDL was removed. Both migrators were relocked. The development account retains its original settings.id read permission.

## Historical Phase 2 provisioning record

**Provisioned. Do not replay the SQL below.** The original procedure is retained for review. Both databases are at 0001. Migration identities are locked, without standing schema DDL. Their version-table DML remains scoped to their own schema. The app has SELECT(id) on development settings. The test user has SELECT and INSERT on test users and INSERT on test admin_slots. All four require SSL. See [the execution record](PROGRESS.md) for actual checks.

Only the two broad port rules were disabled. Before any separately authorized rollback, compare the saved IDs and settings in `C:\Program Files\TeamFund\Rollback\mysql-inbound-before.json` to the current rules. Re-enabling those IDs would reopen remote access.

### Historical network state before hardening

On 2026-12-24 the active Windows network was Public. Domain, Private and Public firewalls were enabled with default inbound block. Enabled inbound rules Port 3306 and Port 33060 allow TCP on all three profiles, any local or remote address, remote port and interface, with no application or service restriction. Public TCP and UDP rules named mysqld target XAMPP, a different executable. No MySQL80-specific block was identified. The sandbox block has user scope. Do not assume it shields MySQL80.

Treat both listeners as reachable from other routed devices. No remote probe, router, NAT or perimeter verification was performed. Before provisioning confirm acceptable isolation on a trusted network or defer. Inventory legitimate remote dependencies, including Safe Ride, separately for each port. If changes are separately approved, preserve required clients with narrow program, profile and source restrictions, retire overlapping broad allows only after validation, and retain rollback settings. A narrower allow alone leaves broad allows effective. Do not change existing rules in this step.

## Approved local-only TLS design

[Recorded fingerprints and handshake evidence](PROGRESS.md) show that the inspected CA validates the live chain. Neither 127.0.0.1 nor localhost matches the leaf. MySQL listens on IPv4 and IPv6 wildcard addresses on both 3306 and 33060. Loopback client settings cannot limit the server listeners. Confirm acceptable existing network isolation with the owner before use. Binding alone does not show whether remote traffic is permitted.

Default to strict chain and endpoint verification. Only the explicitly approved local development profile, including its local synthetic tests, may omit hostname matching on this approved workstation. All conditions below must hold.

1. Use a separate local-only client profile on this Windows workstation. Require trusted deployment context, explicit owner opt-in, local development or local synthetic testing, approved role and exact schema pairing from section 8. Reject missing, unknown or conflicting settings before opening a socket. No real records or live integrations.
2. Accept only literal TCP 127.0.0.1 port 3306. Reject aliases, localhost, IPv6, DNS names, sockets, redirects, tunnels, alternate DSNs, client option files and URL overrides. Check peer address and port. Separate connection pools per profile. Discard pools on policy changes.
3. Require TLS 1.2 or newer, an explicit PyMySQL SSL context with CERT_REQUIRED and only the fingerprint-checked public MySQL CA. Validate the exact single CA certificate in memory before loading those same bytes. No system trust fallback, CERT_NONE, plaintext retry or automatic relaxation on hostname errors. Keep REQUIRE SSL for every account. Fail on missing TLS, trust errors or unexpected peer changes. Check the recorded live leaf fingerprint immediately before each local session or pool startup and stop for review on rotation. The implemented client additionally pins the leaf on the same TLS socket before authentication.
4. After login verify TLS version and cipher, effective account, role, server and intended schema before work. On failure close the connection and abort. Set UTC and verify strict mode per session. Keep migrations and application connections separate.
5. Production builds must exclude the local exception path and CA profile. Require verified chain and matching SAN (hostname or IP), no CN fallback, and reject any exception flag or local profile at startup even if an editable environment variable claims development. Apply strict verification to CI, staging and all other nonlocal contexts. No automatic retry with weaker settings.
6. Before activation test rejection of a production override, unknown environment, wrong host/port/role/schema, missing or changed CA, expired or untrusted leaf, missing TLS, and failed strict SAN match in production. These are planned tests.

CA-only verification can accept an impersonator with another certificate from that CA. TeamFund also checks the actual socket fingerprint. Workbench CA-only connections lack that additional protection. Protect the local workstation and review any certificate rotation.

### Repeat the diagnostic before approved use

The dedicated public CA copy is outside the server directory and repository. Standard users have read and execute access only. Never access private keys. Compare the CA and first leaf fingerprints to PROGRESS.md. Require OpenSSL exit 0, a successful verification result and exact fingerprint matches for the chain diagnostic. Do not pipe away the verification exit status.

```powershell
$openssl = 'C:\Program Files\Git\usr\bin\openssl.exe'
$ca = 'C:\Program Files\TeamFund\Trust\mysql80-ca.pem'
& $openssl x509 -in $ca -noout -fingerprint -sha256
$params = @('s_client','-starttls','mysql','-connect','127.0.0.1:3306','-CAfile',$ca,'-no-CApath','-no-CAstore','-verify_return_error','-purpose','sslserver','-min_protocol','TLSv1.2','-showcerts','-no_ign_eof')
$result = '' | & $openssl @params
if ($LASTEXITCODE -ne 0) { throw 'TLS chain verification failed' }
$result | & $openssl x509 -noout -fingerprint -sha256 -subject -issuer
```

For separate strict diagnostics append `-verify_ip 127.0.0.1` or `-verify_hostname localhost -servername localhost` to the s_client invocation. Both strict checks failed on 2026-12-24. Never turn a strict failure into an automatic fallback.

## 1. Open Workbench after approval

1. Confirm verified network isolation and obtain approval for provisioning and the local privileged session. Ask the server owner to check the latest successful backup job or manifest, time, coverage of the shared instance and account/grant state, access to encrypted media and recovery keys, and evidence of a successful isolated restore. Record only the date and confirmation. If absent, stale, failed or unverified, stop. Do not export, restore or inspect other projects. Use a private desktop without recording, clipboard sync, result logging or screen sharing.
2. Open MySQL Workbench. On Home, choose **+** beside MySQL Connections. Name the new profile **TeamFund local provisioning**. Choose **Standard (TCP/IP)**, hostname `127.0.0.1`, port `3306`, and an authorized local provisioning administrator. Leave Default Schema blank. Do not edit a shared connection. The operator needs metadata visibility, CREATE USER, schema creation and authority to grant the listed privileges. Never give these administrative powers to the application.
3. Stop unless provisioning and this one-time local operator session have both been explicitly approved. Strict **Require and Verify Identity** fails today. Only under that separate operator approval use **SSL > Require and Verify CA** with the verified public CA and the exact loopback profile above. Do not select **Require**, **If available** or **No**. Verify the live fingerprint first. Avoid saving admin credentials and never change a shared profile. Select **Test Connection**, enter the password privately, then **OK** and open the profile.
4. Run the section 2 checks before any writes. Open a new SQL tab with **Ctrl+T**. Copy one block at a time. Place the cursor inside a single statement and choose **Query > Execute Current Statement** (Ctrl+Enter). Check Action Output and the result after each. Never run the entire document. DDL and account management commit independently. On any error, unexpected result or warning stop, record only nonsecret outcomes and review partial state. Never retry blindly, drop objects, reuse existing users or rely on ROLLBACK.

## 2. Preflight with metadata only

```sql
SELECT VERSION(), @@port, CURRENT_USER(), @@global.partial_revokes,
       @@global.mandatory_roles, @@session.sql_mode,
       @@global.generated_random_password_length, @@global.read_only;
SHOW SESSION STATUS LIKE 'Ssl_version';
SHOW SESSION STATUS LIKE 'Ssl_cipher';
SELECT COUNT(*) AS schema_conflicts FROM information_schema.schemata
WHERE LOWER(schema_name) IN ('teamfund_dev','teamfund_test');
SELECT COUNT(*) AS account_conflicts FROM mysql.user
WHERE LOWER(User) IN ('teamfund_app','teamfund_migrator','teamfund_test_user','teamfund_test_migrator');
```

Require MySQL 8.0.32, port 3306, the approved administrator, TLSv1.2 or TLSv1.3 and nonempty TLS cipher, writable service, strict mode, no mandatory roles, both counts zero and generated password length at least 20. If metadata visibility is incomplete or any check fails, stop. Confirm no inherited, proxy or orphan grants, existing object definers for these identities or unrelated wildcard grants over the proposed names with the server owner. Never inspect other projects' rows. Do not change global settings to meet a prerequisite.

The owner observed partial_revokes=0. Recheck immediately before provisioning. If changed, stop for a fresh grant review. Verify any external audit tooling will not capture result contents before generating passwords.

## 3. Create only the two empty schemas

```sql
CREATE DATABASE `teamfund_dev` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE `teamfund_test` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
```

Use these literal names. No USE statement is needed. Refresh the Schemas panel and confirm both names. No tables, migrations or fixtures are part of this step.

## 4. Create the four initially locked accounts

The approved fourth identity, teamfund_test_migrator, was absent from the original conflict check. It is dedicated to disposable test migrations. Do not substitute development credentials.

Run each statement separately. MySQL returns a plaintext generated password once per account. Use a private password manager entry per account labelled with host, port, schema and role. Save only the generated password cell using private direct entry or a local clipboard with history and sync off. Never copy the entire row. Verify the saved entry privately, clear the clipboard, close the result grid and close the tab without saving before continuing in a new tab. Keep screen capture, transcription and result exports off. Never reuse passwords. Do not save results, share screenshots or paste passwords into SQL, chat, logs, terminal arguments or source files. Stop if a password is lost. No password reset is authorized here.

```sql
CREATE USER 'teamfund_app'@'127.0.0.1'
  IDENTIFIED WITH caching_sha2_password BY RANDOM PASSWORD REQUIRE SSL ACCOUNT LOCK;
CREATE USER 'teamfund_migrator'@'127.0.0.1'
  IDENTIFIED WITH caching_sha2_password BY RANDOM PASSWORD REQUIRE SSL ACCOUNT LOCK;
CREATE USER 'teamfund_test_user'@'127.0.0.1'
  IDENTIFIED WITH caching_sha2_password BY RANDOM PASSWORD REQUIRE SSL ACCOUNT LOCK;
CREATE USER 'teamfund_test_migrator'@'127.0.0.1'
  IDENTIFIED WITH caching_sha2_password BY RANDOM PASSWORD REQUIRE SSL ACCOUNT LOCK;
```

## 5. Review grants for partial_revokes=0

Runtime and pytest start with USAGE only. Neither receives schema-wide DML. After migrations, grant minimum rights on reviewed tables or routines individually. Keep journal edits, bootstrap and appointments restricted. Both migrators are powerful even without DROP. Keep them locked outside authorized migration windows and never supply them to the application or pytest.

Initial migration scope is CREATE only on each migrator's own schema for future version-table bootstrap. This permits other table creation within that schema, so keep the accounts locked. No blanket ALTER, INDEX, REFERENCES, DROP, DML, global privileges, roles, PROXY or GRANT OPTION. No FLUSH PRIVILEGES. Recheck partial_revokes=0 (OFF) first. Use one backslash before each underscore in database-level grants. Stop if the setting differs.

```sql
GRANT CREATE ON `teamfund\_dev`.*
  TO 'teamfund_migrator'@'127.0.0.1';
GRANT CREATE ON `teamfund\_test`.*
  TO 'teamfund_test_migrator'@'127.0.0.1';
```

## 6. Inspect before enabling access

```sql
SHOW GRANTS FOR 'teamfund_app'@'127.0.0.1';
SHOW GRANTS FOR 'teamfund_migrator'@'127.0.0.1';
SHOW GRANTS FOR 'teamfund_test_user'@'127.0.0.1';
SHOW GRANTS FOR 'teamfund_test_migrator'@'127.0.0.1';
SELECT User, Host, plugin, ssl_type, account_locked FROM mysql.user
WHERE User IN ('teamfund_app','teamfund_migrator','teamfund_test_user','teamfund_test_migrator');
```

Expect only USAGE (no actual global privilege) and the exact grants above. Stop on unexpected roles, PROXY, broad permissions or different scope. Require exactly four loopback accounts, caching_sha2_password, ssl_type ANY (REQUIRE SSL) and locked status Y. Check the two empty schemas in the Schemas panel. Expect no named data privileges for app or pytest and only the matching CREATE for each migrator. Record redacted pass/fail status. **Stop here. Do not unlock.**

### Partial failure recovery

Statements commit separately. Stop on any unexpected result. Never rerun the whole sequence or use IF NOT EXISTS to adopt objects. Note the last successful statement, sanitized error and time. Use only the authorized metadata checks to reconcile names, hosts, grant scope and lock status against the initial zero counts. Keep new identities locked. If a secret was lost or exposed, request a separately authorized rotation before unlocking. If access unexpectedly succeeded, disconnect and request containment. Obtain owner review for a targeted continuation or rollback of confirmed new TeamFund objects only. Never drop shared objects, reset existing users or restore over MySQL80. A restore rehearsal belongs on a separately approved disposable target.

## 7. Later authenticated isolation checks only

After separate approval, unlock exactly one new account, validate it, close every connection for that account and relock it before moving to the next. Run only the matching line. Recheck account_locked after relocking. Locking does not terminate existing sessions.

```sql
ALTER USER 'teamfund_app'@'127.0.0.1' ACCOUNT UNLOCK;
ALTER USER 'teamfund_migrator'@'127.0.0.1' ACCOUNT UNLOCK;
ALTER USER 'teamfund_test_user'@'127.0.0.1' ACCOUNT UNLOCK;
ALTER USER 'teamfund_test_migrator'@'127.0.0.1' ACCOUNT UNLOCK;
```

### Expected access before table grants

Create four new Workbench profiles using the same verified TCP and SSL settings, one per new identity. Leave Default Schema blank. Close the admin tab. In each separate connection run the following statements one at a time.

```sql
SELECT CURRENT_USER(), CURRENT_ROLE(), @@port, VERSION();
SHOW SESSION STATUS LIKE 'Ssl_version';
SHOW SESSION STATUS LIKE 'Ssl_cipher';
SHOW GRANTS;
SELECT schema_name FROM information_schema.schemata
WHERE schema_name NOT IN ('information_schema','performance_schema','sys','mysql');
```

Require the exact name@127.0.0.1, no active roles, TLS, correct server and only the intended schema visibility. System metadata can be visible. Stop on any unrelated project schema, including Safe Ride. Do not query its tables. Run each USE separately in each profile. Expected denials are error 1044. An unknown database error is not evidence of isolation.

```sql
USE `teamfund_dev`;
USE `teamfund_test`;
```

| Profile | teamfund_dev | teamfund_test |
|---|---|---|
| teamfund_app | Denied until table grants | Denied |
| teamfund_migrator | Allowed | Denied |
| teamfund_test_user | Denied | Denied until fixture grants |
| teamfund_test_migrator | Denied | Allowed |

Any unexpected success blocks use. Disconnect, keep credentials out of the application and request owner review before remediation. Do not alter existing users or remove data. Recheck denials after each privilege change. Later verify actual table-level rights with synthetic fixtures only.

Relock the corresponding account after its checks.

```sql
ALTER USER 'teamfund_app'@'127.0.0.1' ACCOUNT LOCK;
ALTER USER 'teamfund_migrator'@'127.0.0.1' ACCOUNT LOCK;
ALTER USER 'teamfund_test_user'@'127.0.0.1' ACCOUNT LOCK;
ALTER USER 'teamfund_test_migrator'@'127.0.0.1' ACCOUNT LOCK;
```

## 8. Credentials and release gate

Keep passwords in a private password manager. The local loader reads exactly one ignored profile with a Windows DPAPI-wrapped DB_PASSWORD_DPAPI and no interpolation. Never log a DSN or dump the environment.

| Private file | DB_NAME | DB_USER |
|---|---|---|
| .env | teamfund_dev | teamfund_app |
| .env.migration | teamfund_dev | teamfund_migrator |
| .env.test | teamfund_test | teamfund_test_user |
| .env.test-migration | teamfund_test | teamfund_test_migrator |

Do not merge files or fall back to development settings during tests. Keep migrations and tests separate from runtime. Enforce verified TLS, strict mode and UTC per session. Use InnoDB, explicit binary comparisons for provider IDs and digests, UTC DATETIME(6) and Asia/Kolkata business dates.

Before production, migrate TeamFund to a supported security-patched MySQL target. Rehearse reviewed migrations, encrypted backup restoration, denial tests, constraint enforcement, concurrent posting, reconciliation and rollback on a disposable target. Obtain release approval. Never upgrade the shared instance as part of that cutover without separate permission.

References: [Workbench TCP and SSL](https://dev.mysql.com/doc/workbench/en/wb-mysql-connections-methods-standard.html), [CREATE USER](https://dev.mysql.com/doc/refman/8.0/en/create-user.html), [database grant patterns](https://dev.mysql.com/doc/refman/8.0/en/partial-revokes.html), [SHOW GRANTS](https://dev.mysql.com/doc/refman/8.0/en/show-grants.html).

### Future migration privileges, excluded from initial provisioning

CREATE alone was insufficient for Alembic ensure_version metadata access (1142). For these new schemas only, the migrator created the empty revision table with the exact Alembic 0001 SQL after an independent schema check. The grants below are applied. Future revisions need fresh review and explicit authorization.

```sql
GRANT SELECT, INSERT, UPDATE, DELETE ON `teamfund_test`.`alembic_version`
  TO 'teamfund_test_migrator'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE, DELETE ON `teamfund_dev`.`alembic_version`
  TO 'teamfund_migrator'@'127.0.0.1';
```

DELETE supports branch merges and removal of a head. Review ALTER prerequisites such as CREATE and INSERT, backfills and any DROP per revision. Migrate the disposable test schema first. Lock the test migrator and close its sessions before pytest. Use separate processes and credentials for development migrations.

Only the test fixture table grants recorded above are active. No test runtime access to alembic_version.

## Revision 0003 runtime privileges

Retain the Phase 3 restrictions. For each TeamFund schema separately the matching web identity needs UPDATE(first,last) on users, SELECT and UPDATE(age,address) on profiles, SELECT/INSERT and UPDATE(audience) on privacy_rules, SELECT/INSERT/DELETE on privacy_recipients and SELECT/INSERT on contribution_policy, rates, cycles and obligations. Grant SELECT only on verified_allocations. The application never grants itself privileges.

Use the existing locked migrator process with temporary CREATE, REFERENCES and INDEX on the escaped single schema. Apply test first, relock and withdraw temporary privileges before testing. Verify rollback of synthetic data, runtime denials and the full suite before repeating for development. Partial DDL requires operator review. Never drop populated tables as automatic recovery.

## Revision 0004

Use the same test-first, restricted migration window and withdraw temporary DDL rights on relock. Runtime rights on payment_orders, loan_requests, ballots, journals, journal_lines, payment_splits, bank_entries, expense_reviews and finance_notices are SELECT and INSERT only, plus UPDATE(decision,decided_by,decided_at) on loan_requests and UPDATE(matched,notes) on bank_entries. No changes to the existing verified_allocations grant. Keep all finance simulations local and synthetic.

## Revision 0005

Test first using the established temporary DDL window, one scoped migration account at a time. Relock and withdraw DDL rights before running the full suite. Web identities need SELECT and INSERT on reminder_plans, deliveries, delivery_attempts, import_batches and import_rows in their own schema. Only deliveries (due, state, attempts, sent_at) and import_batches (confirmed_at, confirmed_by) get column UPDATE rights. No additional delete or cross-schema access.

For disaster recovery, isolate the restore target and disable mail, scheduler and live adapters. Preserve the encrypted backup and Windows DPAPI access. Restore to a disposable instance only after separate authorization. Check revision, foreign keys, archive decryption, row counts, net allocations against obligations, signed line totals per journal, cash and bank balances, duplicate keys and pending deliveries before cutover. Reconcile ambiguous deliveries manually. The synthetic SQLite rehearsal does not validate a full MySQL restore.

## Historical records deployment gate

Revision 0009 remains the baseline. Do not use archive confirmation to credit balances. Before applying any future history revision, verify the target and take a protected backup with encrypted read-back. Rehearse upgrade, rollback or restore and re-upgrade on disposable MySQL. Compare source counts, ledger totals, reserved advances and existing receipts before and after. Stop on any mismatch. Restore scoped grants and relock migration accounts. Use the documented secure launcher and verify /health and /ready without starting the scheduler. Production requires supported patched MySQL and a separate release approval.

## Dedicated TeamFundMySQL84 instance

The service uses NT SERVICE\TeamFundMySQL84, manual start, C:\ProgramData\TeamFundMySQL84\data and C:\Program Files\TeamFund\MySQL84\my.ini. Windows administrators control the DPAPI-protected administrative credential. The server requires TLS and disables X Protocol, LOCAL INFILE, file import/export and scheduled events. The local issuer key was ephemeral. Replace the certificate and update both reviewed pins before December 2027. Do not reuse the legacy exception.

The isolated restore at revision 0009 matched all table data streams from the scoped source snapshot. Before switching profiles, rule out intervening writes, check web account locks and grants, and preserve the original DPAPI files separately. Never replay the legacy provisioning SQL. A rollback requires the matching old client configuration and profiles, plus reconciliation of any post-cutover activity before switching writers.

## Revision 0011 cutover complete

TeamFundMySQL84 is the current local service. Both schemas reached 0011 after individual test upgrade, rollback and re-upgrade rehearsals for 0010 and 0011. The MySQL80 records are retained as a rollback source. Original DPAPI profiles are preserved under the private Backups directory with the 80 prefix. Current profiles require localhost port 3307, IP SAN verification and pinned TLS. Both migration identities remain locked. Do not run old MySQL80 provisioning commands.

Web identities retain their prior grants and have EXECUTE only for history_read, history_people, history_append, history_period and cycle_eligible. No direct access to the new tables or login view. Apply procedure grants to each schema’s own web identity after a reviewed upgrade under a trusted definer. The definer must be available for views and procedures. Recheck denial cases, repeat encrypted backup and restore rehearsals and verify both schemas before any deployment. The scheduler may ask only for a boolean eligibility decision without an interactive session. Keep it disabled until separately authorized.

## Revision 0012 local status

Both schemas passed the 0012 upgrade after encrypted snapshot mysql84-0011-639340776180115633.dpapi and a test upgrade, rollback and re-upgrade. The new procedures require schema-local EXECUTE grants only. Preserve the trusted definer. No finalized history existed at this cutover. For another installation with existing history, rebuild the summary under an authenticated primary session before exposing charts. Do not replay the local installation commands.

## Revision 0013 local status

TeamFundMySQL84 on localhost port 3307 hosts both schemas at 0013. Authenticated TeamFund-only backup read-back and a test upgrade, rollback and re-upgrade preceded development cutover. Profile gender update access was granted per schema. Record counts and account sums matched pre-migration checks. MySQL80 remains untouched.

## Revision 0014 local update

TeamFundMySQL84 on port 3307 reached 0014 in both schemas. A verified encrypted backup preceded each upgrade. The test upgrade, downgrade and re-upgrade preceded development. Migration accounts remained locked. See DATABASE_SCHEMA.md for scoped web grants. Keep the legacy MySQL80 service separate.
