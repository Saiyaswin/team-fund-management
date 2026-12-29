"""Append-only historical records and narrowly scoped proof of first login."""
from alembic import op

revision = "0010"
down_revision = "0009"

SESSION = """FROM sessions s JOIN users u ON u.id=s.user_id
    LEFT JOIN admin_slots a ON a.user_id=u.id
    WHERE s.jwt_id=sid AND s.user_id=caller AND s.revoked_at IS NULL
    AND s.expires_at>UTC_TIMESTAMP(6) AND u.state='ACTIVE' AND u.verified_at IS NOT NULL"""
PRIMARY = f"EXISTS (SELECT 1 {SESSION} AND a.slot IN (1,8))"


def upgrade():
    op.execute("""CREATE TABLE historical_records (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
        source VARCHAR(64) NOT NULL UNIQUE,
        member BIGINT UNSIGNED NULL,
        actor BIGINT UNSIGNED NOT NULL,
        journal BIGINT UNSIGNED NULL UNIQUE,
        created_at DATETIME(6) NOT NULL,
        encrypted BLOB NOT NULL,
        FOREIGN KEY (member) REFERENCES users(id),
        FOREIGN KEY (actor) REFERENCES users(id),
        FOREIGN KEY (journal) REFERENCES journals(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci""")
    op.execute("""CREATE SQL SECURITY DEFINER VIEW historical_logins AS
        SELECT a.entity_id AS member, MIN(a.occurred_at) AS first_login
        FROM audit_events a JOIN users u ON u.id=a.entity_id
        WHERE a.action='login' AND a.entity='users' AND a.actor=a.entity_id
        AND a.occurred_at >= u.verified_at AND a.occurred_at >= u.decided_at
        GROUP BY a.entity_id""")
    op.execute(f"""CREATE PROCEDURE history_people(IN caller BIGINT UNSIGNED, IN sid CHAR(64))
        SQL SECURITY DEFINER READS SQL DATA
        SELECT member,first_login FROM historical_logins WHERE {PRIMARY}""")
    op.execute(f"""CREATE PROCEDURE history_read(IN caller BIGINT UNSIGNED, IN sid CHAR(64), IN full_access BOOLEAN)
        SQL SECURITY DEFINER READS SQL DATA
        SELECT h.encrypted,h.journal,h.created_at,h.actor FROM historical_records h
        WHERE EXISTS (SELECT 1 {SESSION} AND ((full_access=1 AND a.slot IN (1,8))
          OR (full_access=0 AND h.member=caller))) ORDER BY h.id""")
    op.execute(f"""CREATE PROCEDURE history_append(IN caller BIGINT UNSIGNED, IN sid CHAR(64),
        IN src VARCHAR(64), IN uid BIGINT UNSIGNED, IN jid BIGINT UNSIGNED, IN payload BLOB)
        SQL SECURITY DEFINER MODIFIES SQL DATA
        INSERT INTO historical_records (source,member,actor,journal,created_at,encrypted)
        SELECT src,uid,caller,jid,UTC_TIMESTAMP(6),payload WHERE {PRIMARY}
        AND (uid IS NULL OR EXISTS (SELECT 1 FROM historical_logins WHERE member=uid))""")


def downgrade():
    # Fail before losing any history. Restore a backup for populated systems.
    op.execute("CREATE TEMPORARY TABLE history_guard (n BIGINT CHECK (n=0))")
    op.execute("INSERT INTO history_guard SELECT COUNT(*) FROM historical_records")
    op.execute("DROP TEMPORARY TABLE history_guard")
    for name in ("history_append", "history_read", "history_people"):
        op.execute("DROP PROCEDURE " + name)
    op.execute("DROP VIEW historical_logins")
    op.execute("DROP TABLE historical_records")
