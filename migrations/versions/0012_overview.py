"""Narrow, session-checked overview data. No table grants for web identities."""
from alembic import op

revision="0012"
down_revision="0011"

AUTH="""EXISTS (SELECT 1 FROM sessions s JOIN users u ON u.id=s.user_id
    WHERE s.user_id=caller AND s.jwt_id=sid AND s.revoked_at IS NULL
    AND s.expires_at>UTC_TIMESTAMP(6) AND u.state='ACTIVE'
    AND u.verified_at IS NOT NULL AND u.decided_at IS NOT NULL)"""
PRIMARY=AUTH+" AND EXISTS (SELECT 1 FROM admin_slots WHERE user_id=caller AND slot IN (1,8))"
ARGS="IN caller BIGINT UNSIGNED, IN sid CHAR(64)"
VISIBLE="""NOT EXISTS (SELECT 1 FROM privacy_rules r WHERE r.owner=m.id AND r.field IN ('contact','status')
   AND r.audience<>'all' AND NOT (r.audience='selected' AND EXISTS (
       SELECT 1 FROM privacy_recipients rr WHERE rr.rule_id=r.id AND rr.viewer=caller)))"""


def upgrade():
    op.execute("""CREATE TABLE member_overview (
        id TINYINT PRIMARY KEY CHECK (id=1),
        team_name VARCHAR(80) NOT NULL DEFAULT 'TeamFund',
        summary JSON NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci""")
    op.execute("INSERT INTO member_overview(id) VALUES(1)")
    op.execute(f"""CREATE PROCEDURE overview_read({ARGS})
        SQL SECURITY DEFINER READS SQL DATA
        SELECT team_name,JSON_EXTRACT(summary,'$.months') AS totals
        FROM member_overview WHERE id=1 AND {AUTH}""")
    op.execute(f"""CREATE PROCEDURE overview_name({ARGS}, IN title VARCHAR(80))
        SQL SECURITY DEFINER MODIFIES SQL DATA
        UPDATE member_overview SET team_name=title WHERE id=1 AND {PRIMARY}
        AND CHAR_LENGTH(TRIM(title))>0 AND title NOT REGEXP '[[:cntrl:]]'""")
    op.execute(f"""CREATE PROCEDURE overview_publish({ARGS}, IN payload JSON)
        SQL SECURITY DEFINER MODIFIES SQL DATA
        UPDATE member_overview SET summary=payload WHERE id=1 AND {PRIMARY}""")
    op.execute(f"""CREATE PROCEDURE overview_dates({ARGS})
        SQL SECURITY DEFINER READS SQL DATA
        SELECT m.id,p.joined FROM member_overview o JOIN JSON_TABLE(o.summary,'$.joined[*]'
            COLUMNS (uid BIGINT PATH '$[0]', joined DATE PATH '$[1]')) AS p ON TRUE
        JOIN users m ON m.id=p.uid WHERE {AUTH} AND m.state='ACTIVE' AND m.verified_at IS NOT NULL
        AND m.decided_at IS NOT NULL AND (m.id=caller OR ({VISIBLE} AND EXISTS (
          SELECT 1 FROM privacy_rules r WHERE r.owner=m.id AND r.field='joined'
          AND (r.audience='all' OR (r.audience='selected' AND EXISTS (
            SELECT 1 FROM privacy_recipients rr WHERE rr.rule_id=r.id AND rr.viewer=caller))))))""")
    op.execute(f"""CREATE PROCEDURE overview_champions({ARGS})
        SQL SECURITY DEFINER READS SQL DATA
        SELECT m.first,m.last FROM member_overview o JOIN JSON_TABLE(o.summary,'$.leaders[*]'
            COLUMNS (uid BIGINT PATH '$[0]', period_key CHAR(7) PATH '$[1]', place_no FOR ORDINALITY)) AS p ON TRUE
        JOIN users m ON m.id=p.uid WHERE {AUTH} AND m.state='ACTIVE' AND m.verified_at IS NOT NULL
        AND m.decided_at IS NOT NULL AND {VISIBLE}
        AND p.period_key=LEFT(CAST(UTC_TIMESTAMP()+INTERVAL 330 MINUTE AS CHAR),7)
        ORDER BY p.place_no LIMIT 2""")


def downgrade():
    for proc in ("overview_champions","overview_dates","overview_publish","overview_name","overview_read"):
        op.execute("DROP PROCEDURE "+proc)
    op.execute("DROP TABLE member_overview")
