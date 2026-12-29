"""Minimal cycle eligibility projection. No direct runtime table privileges."""
from alembic import op

revision="0011"
down_revision="0010"


def upgrade():
    op.execute("""CREATE TABLE historical_periods (
        source VARCHAR(64) NOT NULL PRIMARY KEY,
        member BIGINT UNSIGNED NOT NULL,
        starts DATE NULL, ends DATE NULL, cancels VARCHAR(64) NULL UNIQUE,
        FOREIGN KEY (source) REFERENCES historical_records(source),
        FOREIGN KEY (member) REFERENCES users(id),
        FOREIGN KEY (cancels) REFERENCES historical_periods(source),
        CHECK (ends IS NULL OR starts <= ends),
        CHECK (cancels IS NULL OR (starts IS NULL AND ends IS NULL))
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci""")
    op.execute("""CREATE PROCEDURE history_period(IN caller BIGINT UNSIGNED, IN sid CHAR(64),
        IN src VARCHAR(64), IN uid BIGINT UNSIGNED, IN first_month DATE, IN last_month DATE, IN canceled VARCHAR(64))
        SQL SECURITY DEFINER MODIFIES SQL DATA
        INSERT INTO historical_periods (source,member,starts,ends,cancels)
        SELECT h.source,h.member,first_month,last_month,canceled FROM historical_records h
        JOIN admin_slots a ON a.user_id=h.actor JOIN users u ON u.id=a.user_id
        JOIN sessions s ON s.user_id=u.id
        WHERE h.actor=caller AND h.member=uid AND h.source=src AND h.journal IS NULL
        AND a.slot IN (1,8) AND s.jwt_id=sid AND s.revoked_at IS NULL
        AND s.expires_at>UTC_TIMESTAMP(6) AND u.state='ACTIVE' AND u.verified_at IS NOT NULL
        AND (canceled IS NULL OR EXISTS (SELECT 1 FROM historical_records old_record
          WHERE old_record.source=canceled AND old_record.member=uid))""")
    op.execute("""CREATE PROCEDURE cycle_eligible(IN uid BIGINT UNSIGNED, IN cycle_month DATE)
        SQL SECURITY DEFINER READS SQL DATA
        SELECT IF(COUNT(*)=0,1,MAX(IF(p.starts IS NOT NULL AND cycle_month>=p.starts
            AND (p.ends IS NULL OR cycle_month<=p.ends),1,0))) AS eligible
        FROM historical_periods p LEFT JOIN historical_periods c ON c.cancels=p.source
        WHERE p.member=uid AND p.cancels IS NULL AND c.source IS NULL""")


def downgrade():
    op.execute("CREATE TEMPORARY TABLE period_guard (n BIGINT CHECK (n=0))")
    op.execute("INSERT INTO period_guard SELECT COUNT(*) FROM historical_periods")
    op.execute("DROP TEMPORARY TABLE period_guard")
    op.execute("DROP PROCEDURE cycle_eligible")
    op.execute("DROP PROCEDURE history_period")
    op.execute("DROP TABLE historical_periods")
