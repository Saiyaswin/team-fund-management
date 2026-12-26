"""Preserve seats 1–7. Only the separate insert-only view can appoint seat 8."""
from alembic import op

revision="0009"
down_revision="0008"


def resize(old,new,count):
    op.execute(f"ALTER TABLE admin_slots DROP CHECK ck_admin_slots_{old}_slots, "
               f"ADD CONSTRAINT ck_admin_slots_{new}_slots CHECK (slot BETWEEN 1 AND {count})")


def upgrade():
    resize("seven","eight",8)
    op.execute("CREATE SQL SECURITY DEFINER VIEW second_primary AS "
               "SELECT slot,user_id,appointed_by,appointed_at FROM admin_slots "
               "WHERE slot=8 AND appointed_by IS NOT NULL AND user_id<>appointed_by "
               "WITH CASCADED CHECK OPTION")


def downgrade():
    # MySQL validates the narrower check before dropping the view.
    resize("eight","seven",7)
    op.execute("DROP VIEW second_primary")
