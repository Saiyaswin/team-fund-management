"""Account profiles, one-time credentials, revocable sessions and slot-2 writes."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0002"
down_revision = "0001"
branch_labels = depends_on = None
OPTIONS = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci")


def base():
    return (
        sa.Column("id", mysql.BIGINT(unsigned=True), primary_key=True),
        sa.Column("user_id", mysql.BIGINT(unsigned=True),
                  sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    )


def digest(name):
    return sa.Column(name, mysql.CHAR(64, charset="ascii", collation="ascii_bin"),
                     nullable=False, unique=True)


def upgrade():
    op.create_table("profiles", *base(),
                    sa.Column("age", mysql.SMALLINT(unsigned=True)),
                    sa.Column("address", sa.Text()), **OPTIONS)
    op.create_index("uq_profiles_user_id", "profiles", ["user_id"], unique=True)
    op.create_table("tokens", *base(),
                    sa.Column("purpose", sa.String(64), nullable=False), digest("digest"),
                    sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
                    sa.Column("consumed_at", mysql.DATETIME(fsp=6)), **OPTIONS)
    op.create_index("ix_tokens_user_id_purpose", "tokens", ["user_id", "purpose"])
    op.create_table("sessions", *base(), digest("jwt_id"), digest("refresh_digest"),
                    sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
                    sa.Column("revoked_at", mysql.DATETIME(fsp=6)), **OPTIONS)
    op.create_index("ix_sessions_user_id_expires_at", "sessions", ["user_id", "expires_at"])
    # Runtime has SELECT on admin_slots. Only this constrained view accepts writes.
    op.execute("CREATE SQL SECURITY DEFINER VIEW secondary_slots AS "
               "SELECT id, slot, user_id, appointed_by, appointed_at FROM admin_slots "
               "WHERE slot = 2 AND appointed_by IS NOT NULL WITH CASCADED CHECK OPTION")


def downgrade():
    op.execute("DROP VIEW secondary_slots")
    for table in ("sessions", "tokens", "profiles"):
        op.drop_table(table)
