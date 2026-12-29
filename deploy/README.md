# Phase 15 · private release rehearsal

Preparation only. Use a new isolated Linux amd64 host and **synthetic data**. Never attach MySQL80, its volume, local credentials or the Windows TLS exception. No deployment, public ingress, financial actions or real mail is approved. Commands below are for the future authorized operator.

**Release blocked at revision 0014.** Selected role checks passed on disposable Windows MySQL. Linux role coverage remains pending. Do not execute the provisioning steps below until a reviewed role and definer grant matrix passes an isolated Linux rehearsal. Verify routine export and restore with the restricted backup account. Do not grant global access to make the dump succeed. Verify the exact server version string against the image digest and preserve fail-closed checks.

## Zero-cost private cloud rehearsal

1. Use an existing no-charge Linux AMD64 allocation with encrypted disk, private access, DNS and independent backup space. Check quotas including IPv4, snapshots and traffic. Stop if any cost is possible. ARM64 needs verified image manifests, wheel hashes and native tests.
2. Keep inbound access closed and HTTPS on loopback. Use an existing delegated hostname and [Let's Encrypt DNS-01](https://letsencrypt.org/docs/challenge-types/) with narrowly scoped DNS credentials outside containers. Stage renewal, replace both certificate files, recreate Nginx and verify the chain and hostname through a private tunnel.
3. Follow the private provisioning steps below with synthetic fixtures. Check Compose rendering, image provenance, Nginx syntax, /health and /ready over HTTPS and cookie persistence across web recreation. Leave jobs and outbound mail disabled. Rehearse recovery before requesting approval for ingress.

## Evidence and key recovery

Pre-create EVIDENCE_DIR on encrypted storage outside Git, owned by UID 10001 with mode 0700. Keep it separate from backup and secret directories. Escrow session and archive keys independently. Recover each into a clean secret mount and verify session continuity and authenticated reads. Provision independent Linux credentials. Preserve Windows DPAPI profiles.

For an approved offline rehearsal under the original Windows identity, use tools.evidence_migration.rewrap(source, target, owner, key) per verified file from an immutable copy into a private empty directory. Supply the actor ID from a trusted manifest and the Fernet key in memory. Compare counts and owner-bound hashes after Linux recovery. Retain originals. This covers external files only. Database-resident DPAPI blobs still require a separately reviewed conversion.

## Prerequisites and trust

Use current Docker Engine with Compose v2, Bash, GNU coreutils, age, private DNS, restricted host access and encrypted volumes. Review the digest pins, image provenance, OS and Python advisories, SBOM and dependency hashes for every build. The [MySQL 8.4 release notes](https://dev.mysql.com/doc/relnotes/mysql/8.4/en/) identify 8.4.13.1 as the November critical update. Recheck the [official tags](https://hub.docker.com/_/mysql) and patch level before release. Refresh Compose, restore script and the runtime version check together. Validate the actual VERSION() result. Do not relax the check to allow an older patch. The Linux lock is separate from the Windows environment. The build requires CPython 3.12, Linux x86-64 and hashed binary wheels only.

Copy production.env.example to a private absolute path outside Git. Set RELEASE to the reviewed commit SHA and PUBLIC_HOST to the lowercase DNS name on the certificate. The reserved example host intentionally fails startup. Never put passwords in the environment file. Create SECRET_DIR outside the project using a secret manager. Each key below names a separate file. Mount only the required secrets. For Compose file sources, host ownership and permissions matter. Verify readability as the container UID without printing values. Use directory mode 0700, individual files 0400 or narrowly scoped group reads. Account for UID remapping. No world-readable private keys.

- mysql_root, web_password, worker_password, migrator_password and bootstrap_password are distinct high-entropy printable ASCII credentials, at least 32 characters. Root is local socket only. MySQL reads the initialization password only on a fresh volume. Changing the file does not alter an existing account.
- db_ca is the independent public trust chain. db_cert and db_key belong only to MySQL. Require a server-auth certificate with DNS SAN mysql. Keep the issuing key offline. Verify chain, dates, SANs and key access as the mysql UID. Clients require authenticated TLS 1.2 or 1.3. Never use the local hostname exception.
- fullchain and https_key are the HTTPS chain and matching key for Nginx UID 101. Check expiration and renew before expiry. Replace atomically, recreate the container to refresh mounts, run nginx -t and verify the served chain. Only HTTPS on host loopback port 443 is published. No HTTP fallback. The trusted proxy is 172.30.86.2 only. Check subnet conflicts and block unapproved egress including cloud metadata. Restrict inbound traffic to the authorized test client. Never expose database or app ports.
- session_key is 48 random bytes encoded as 96 hexadecimal characters. Rotation invalidates sessions. archive_key is an independent Fernet key. Escrow it separately from backups. Rotation requires an approved re-encryption rehearsal. Existing DPAPI archives are not portable. Never import local synthetic account or archive tables into production.
- brevo_api_key is an independent API key mounted as a protected secret. Set BREVO_FROM to a verified sender and enable BREVO_ENABLED only with owner approval. Use protected logs for provider IDs. Web and scheduler require verified HTTPS to api.brevo.com:443. Jobs additionally require SCHEDULE_ENABLED=true.
- backup_cnf is a protected MySQL [client] option file containing user=tf_backup and its unique password. Use only a backup operator-controlled host for recovery keys.

## Build and test before any release

Run from the repository root. Use a fresh isolated host for each environment. Never reuse a rehearsal volume for a release.

```bash
export ENV_FILE=/etc/teamfund/rehearsal.env
dc() { docker compose --env-file "$ENV_FILE" -f deploy/compose.yaml "$@"; }
dc --profile ops --profile jobs config --quiet
dc build --pull web
dc run --rm --no-deps --entrypoint nginx nginx -t
dc run --rm --no-deps --entrypoint mysqld mysql --defaults-extra-file=/etc/mysql/conf.d/teamfund.cnf --validate-config
dc up -d mysql
dc exec mysql mysql --protocol=socket -uroot -p
```

Use a private console without recording or client history. Never pass passwords on the command line. Verify TLS status, strict mode, UTC, binlog settings and no remote root account. Create fresh tf_web, tf_worker, tf_migrator, tf_bootstrap and tf_backup identities with host %, caching_sha2_password, REQUIRE SSL, generated unique passwords and ACCOUNT LOCK. The % host is confined to a dedicated internal network with no published DB listener. Use a private operator session and capture generated passwords directly into protected secret storage. No automatic account creation or global grants.

1. For the initial migration window only, grant tf_migrator SELECT, INSERT, UPDATE, DELETE, CREATE, CREATE VIEW, CREATE ROUTINE, ALTER, INDEX and REFERENCES on teamfund.* and unlock it. Inspect revisions through 0014 first. Limit DROP to secondary_slots for ALTER VIEW. Review automatic routine grants on revocation. Run `dc run --rm migrate`. Immediately relock and revoke the temporary schema grants **even if migration fails**. DDL can commit partially. Inspect the schema before retrying. Do not run a blind downgrade.
2. From the private DBA console apply [reviewed table grants](grants.sql.in) on the fresh schema. The locked migrator retains scoped rights for definer views and procedures. Verify SHOW GRANTS, definer, CHECK OPTION, revision 0014 and all account locks. No sandbox posting grants. Unlock web only. Keep bootstrap, worker and backup locked outside authorized use.
3. Run `dc up -d web nginx`, then `dc ps`. Validate /health and /ready through the certified name mapped privately to 127.0.0.1, without bypassing TLS. Test wrong SAN, certificate rotation, wrong role, stale revision, invalid Host, spoofed forwarding headers, CSRF, cookie flags, rate limiting and disabled docs and sandbox. Verify the login and member pages visually on desktop and mobile. Restrict logs and disable request-body capture.
4. With approved Brevo test mail, register and verify a synthetic owner. Temporarily unlock tf_bootstrap, use `dc run --rm bootstrap` interactively, then immediately relock. Verify a second bootstrap is rejected. Keep web at one worker until distributed throttling is tested.
5. Only after separate approval of schedules and mail, unlock tf_worker and run `dc --profile jobs up -d scheduler`. Require exactly one replica, an exclusive connection-owned scheduler lock and fresh heartbeat. Exercise worker restart, skipped intervals, duplicate suppression, paid-month cancellation, and notification retry. Leave payments, lending and unapproved rules disabled.
6. Before requesting release approval, repeat the full integration suite on a dedicated 8.4 test harness. The Windows live fixture intentionally targets only teamfund_test on MySQL80. Do not repoint it. Verify backup, restore and rollback against the reviewed build. Monitor readiness, error rates, latency, pool and connection limits, disk, backup age, certificate expiry, binlog continuity, reconciliation and scheduler heartbeat. Health status alone does not alert or restart unhealthy processes.

## Encrypted backup and restore

Approve RPO, RTO, retention, key custody and an external schedule first. Stop writes and migrations, capture a protected revision, counts and balance manifest, and verify all tables are InnoDB. Temporarily unlock tf_backup. Export absolute ENV_FILE, external BACKUP_DIR, the exact web EVIDENCE_DIR and approved AGE_RECIPIENT. Run `bash deploy/backup.sh` and relock on every exit. It streams schema data and views plus ten release-generated procedures into age. Verify no trigger, event or routine drift from 0014 first. [mysqldump --routines](https://dev.mysql.com/doc/refman/8.4/en/mysqldump.html) requires global SELECT. The isolated routines service uses reviewed migrations instead. Keep both timestamp-matched SQL and evidence archives with checksums. The drill authenticates and lists the evidence tar. Separately restore it privately and verify every owner digest against the manifest. Review definer permissions separately. Preserve account definitions, grants, key versions, server configuration, build digests and binlog positions separately in encrypted escrow. Ship encrypted copies and continuous binary logs to independently protected immutable off-host storage. Verify checksums there. A checksum is not a restore.

On an isolated recovery host, use a new empty drill-only directory with root and client.cnf containing matching disposable local root credentials. Set DRILL_SECRET_DIR and AGE_IDENTITY to absolute paths. From the backup directory run `bash /path/to/deploy/restore-drill.sh teamfund-YYYYMMDDTHHMMSSZ.sql.age`. It authenticates the archive before importing into a new network-disabled container, checks schema, journal balance and allocation bounds, and removes only its disposable instance. Compare private totals with the original manifest. For a complete recovery rehearsal also restore grants and key material in a fresh isolated stack, verify archive decryption, replay reviewed binlogs to the chosen cutoff, reconcile balances, verify access denials and pending deliveries with mail disabled, measure recovery time and document deviations. Never restore over the original.

## Rollback

On failed smoke checks, stop ingress, worker and web. Lock operator accounts and preserve evidence. For compatible schemas, select the previous reviewed image digest and configuration, recreate web and recheck readiness before Nginx and the singleton worker. For incompatible data, retain the failed volume offline, restore the last validated backup into a fresh isolated stack, reconcile subsequent writes and request authorization before switching traffic. Never delete the old volume or send duplicate messages. No public cutover is authorized here.
