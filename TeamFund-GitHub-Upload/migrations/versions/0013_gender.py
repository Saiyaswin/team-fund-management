"""Optional, private self-description. Never backfill existing members."""
from alembic import op
import sqlalchemy as sa

revision = "0013"
down_revision = "0012"


def upgrade():
    op.add_column("profiles", sa.Column("gender", sa.String(24), nullable=True))


def downgrade():
    if not op.get_context().as_sql and op.get_bind().scalar(
        sa.text("SELECT COUNT(*) FROM profiles WHERE gender IS NOT NULL")
    ):
        raise RuntimeError("Preserve self-selected profile values before downgrade.")
    op.drop_column("profiles", "gender")
