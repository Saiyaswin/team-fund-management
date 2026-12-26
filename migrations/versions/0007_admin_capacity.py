"""Expand administrator capacity without changing appointments or view grants."""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = depends_on = None


def resize(old, new, limit):
    # MySQL validates all existing rows before replacing the constraint. A
    # downgrade with occupied seats above two must fail, never remove people.
    op.execute(f"ALTER TABLE admin_slots DROP CHECK ck_admin_slots_{old}_slots, "
               f"ADD CONSTRAINT ck_admin_slots_{new}_slots CHECK (slot BETWEEN 1 AND {limit})")
    op.execute("ALTER SQL SECURITY DEFINER VIEW secondary_slots AS "
               "SELECT id,slot,user_id,appointed_by,appointed_at FROM admin_slots "
               f"WHERE slot BETWEEN 2 AND {limit} AND appointed_by IS NOT NULL "
               "WITH CASCADED CHECK OPTION")


def upgrade():
    resize("two","seven",7)


def downgrade():
    resize("seven","two",2)
