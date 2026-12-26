"""Member cash submissions, separate from verified receipts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import BIGINT, DATETIME
from app.db.base import MYSQL

revision="0008"
down_revision="0007"

def upgrade():
    op.create_table("cash_submissions",
        sa.Column("id",BIGINT(unsigned=True),primary_key=True),
        sa.Column("order_id",BIGINT(unsigned=True),sa.ForeignKey("payment_orders.id",ondelete="RESTRICT"),unique=True,nullable=False),
        sa.Column("recipient",BIGINT(unsigned=True),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("day",sa.Date(),nullable=False),
        sa.Column("remarks",sa.String(500),nullable=False),
        sa.Column("status",sa.String(12),nullable=False),
        sa.Column("reviewer",BIGINT(unsigned=True),sa.ForeignKey("users.id",ondelete="RESTRICT")),
        sa.Column("reviewed_at",DATETIME(fsp=6)),
        sa.Column("reason",sa.String(500)),
        sa.CheckConstraint("status IN ('PENDING','APPROVED','REJECTED')",name="decision"),**MYSQL)

def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM cash_submissions LIMIT 1")).first():
        raise RuntimeError("Preserve existing cash submissions.")
    op.drop_table("cash_submissions")
