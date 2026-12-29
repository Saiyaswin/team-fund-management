"""Private conversations, immutable messages and individual read positions."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import BIGINT, DATETIME

revision = "0014"
down_revision = "0013"
options = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci")


def pk():
    return sa.Column("id", BIGINT(unsigned=True), primary_key=True)


def ref(name, target="users"):
    return sa.Column(name, BIGINT(unsigned=True), sa.ForeignKey(target+".id", ondelete="RESTRICT"), nullable=False)


def upgrade():
    op.create_table("member_queries", pk(), ref("member"),
        sa.Column("subject", sa.String(120), nullable=False),
        sa.Column("category", sa.String(12), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("updated_at", DATETIME(fsp=6), nullable=False), **options)
    op.create_index("ix_member_queries_member_updated_at","member_queries",["member","updated_at"])
    op.create_table("query_messages", pk(), ref("thread","member_queries"), ref("sender"),
        sa.Column("body", sa.String(1500), nullable=False),
        sa.Column("created_at", DATETIME(fsp=6), nullable=False), **options)
    op.create_index("ix_query_messages_thread_id","query_messages",["thread","id"])
    op.create_table("query_reads", pk(), ref("thread","member_queries"), ref("reader"),
        ref("latest","query_messages"), sa.UniqueConstraint("thread","reader"), **options)


def downgrade():
    if op.get_context().as_sql or op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM member_queries")):
        raise RuntimeError("Only downgrade an empty, isolated test schema online.")
    for name in ("query_reads","query_messages","member_queries"):
        op.drop_table(name)
