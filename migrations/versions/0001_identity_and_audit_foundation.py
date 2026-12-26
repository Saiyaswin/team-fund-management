"""Identity and audit foundation

Revision ID: 0001
Revises:
Create Date: 2026-12-24 21:09:03.929360

"""
from typing import Sequence, Union

from sqlalchemy.dialects import mysql
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0001'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('users',
        sa.Column('first', sa.String(length=191), nullable=False),
        sa.Column('last', sa.String(length=191), nullable=False),
        sa.Column('email', sa.String(length=191), nullable=False),
        sa.Column('mobile', sa.String(length=191), nullable=False),
        sa.Column('password_hash', sa.String(length=191), nullable=False),
        sa.Column('state', sa.String(length=64), nullable=False),
        sa.Column('verified_at', mysql.DATETIME(fsp=6), nullable=True),
        sa.Column('decided_by', mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column('decided_at', mysql.DATETIME(fsp=6), nullable=True),
        sa.Column('created_at', mysql.DATETIME(fsp=6), nullable=False),
        sa.Column('id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.ForeignKeyConstraint(['decided_by'], ['users.id'], name=op.f('fk_users_decided_by'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
        sa.UniqueConstraint('email', name=op.f('uq_users_email')),
        sa.UniqueConstraint('mobile', name=op.f('uq_users_mobile')),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_0900_ai_ci',
        mysql_engine='InnoDB'
    )
    op.create_index(op.f('ix_users_decided_by'), 'users', ['decided_by'], unique=False)
    op.create_index(op.f('ix_users_state_created_at'), 'users', ['state', 'created_at'], unique=False)
    op.create_table('admin_slots',
        sa.Column('slot', mysql.TINYINT(unsigned=True), nullable=False),
        sa.Column('user_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('appointed_by', mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column('appointed_at', mysql.DATETIME(fsp=6), nullable=False),
        sa.Column('id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.CheckConstraint('slot IN (1, 2)', name=op.f('ck_admin_slots_two_slots')),
        sa.ForeignKeyConstraint(['appointed_by'], ['users.id'], name=op.f('fk_admin_slots_appointed_by'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_admin_slots_user_id'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_admin_slots')),
        sa.UniqueConstraint('slot', name=op.f('uq_admin_slots_slot')),
        sa.UniqueConstraint('user_id', name=op.f('uq_admin_slots_user_id')),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_0900_ai_ci',
        mysql_engine='InnoDB'
    )
    op.create_index(op.f('ix_admin_slots_appointed_by'), 'admin_slots', ['appointed_by'], unique=False)
    op.create_table('audit_events',
        sa.Column('actor', mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column('action', sa.String(length=64), nullable=False),
        sa.Column('entity', sa.String(length=64), nullable=False),
        sa.Column('entity_id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('request_key', sa.String(length=191), nullable=False),
        sa.Column('changes', sa.JSON(none_as_null=True), nullable=False),
        sa.Column('occurred_at', mysql.DATETIME(fsp=6), nullable=False),
        sa.Column('id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.ForeignKeyConstraint(['actor'], ['users.id'], name=op.f('fk_audit_events_actor'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_events')),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_0900_ai_ci',
        mysql_engine='InnoDB'
    )
    op.create_index(op.f('ix_audit_events_actor_occurred_at'), 'audit_events', ['actor', 'occurred_at'], unique=False)
    op.create_index(op.f('ix_audit_events_entity_entity_id'), 'audit_events', ['entity', 'entity_id'], unique=False)
    op.create_table('settings',
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('value', sa.JSON(none_as_null=True), nullable=False),
        sa.Column('updated_by', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('updated_at', mysql.DATETIME(fsp=6), nullable=False),
        sa.Column('id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], name=op.f('fk_settings_updated_by'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_settings')),
        sa.UniqueConstraint('name', name=op.f('uq_settings_name')),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_0900_ai_ci',
        mysql_engine='InnoDB'
    )
    op.create_index(op.f('ix_settings_updated_by'), 'settings', ['updated_by'], unique=False)
    op.create_table('admin_grants',
        sa.Column('secondary_slot', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('permission', sa.String(length=64), nullable=False),
        sa.Column('granted_by', mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column('granted_at', mysql.DATETIME(fsp=6), nullable=False),
        sa.Column('id', mysql.BIGINT(unsigned=True), nullable=False),
        sa.ForeignKeyConstraint(['granted_by'], ['users.id'], name=op.f('fk_admin_grants_granted_by'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['secondary_slot'], ['admin_slots.id'], name=op.f('fk_admin_grants_secondary_slot'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_admin_grants')),
        sa.UniqueConstraint('secondary_slot', 'permission', name=op.f('uq_admin_grants_secondary_slot_permission')),
        mysql_charset='utf8mb4',
        mysql_collate='utf8mb4_0900_ai_ci',
        mysql_engine='InnoDB'
    )
    op.create_index(op.f('ix_admin_grants_granted_by'), 'admin_grants', ['granted_by'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('admin_grants')
    op.drop_table('settings')
    op.drop_table('audit_events')
    op.drop_table('admin_slots')
    op.drop_table('users')
