from datetime import datetime

from sqlalchemy import CheckConstraint, Index, String, UniqueConstraint
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import MYSQL, Base, reference


class User(Base):
    __tablename__ = "users"
    __table_args__ = (Index(None, "state", "created_at"), Index(None, "decided_by"), MYSQL)

    first: Mapped[str] = mapped_column(String(191))
    last: Mapped[str] = mapped_column(String(191))
    email: Mapped[str] = mapped_column(String(191), unique=True)
    mobile: Mapped[str] = mapped_column(String(191), unique=True)
    password_hash: Mapped[str] = mapped_column(String(191), deferred=True)
    state: Mapped[str] = mapped_column(String(64))
    verified_at: Mapped[datetime | None]
    decided_by: Mapped[int | None] = reference()
    decided_at: Mapped[datetime | None]
    created_at: Mapped[datetime]


class AdminSlot(Base):
    __tablename__ = "admin_slots"
    __table_args__ = (
        CheckConstraint("slot BETWEEN 1 AND 8", name="eight_slots"),
        UniqueConstraint("user_id"), Index(None, "appointed_by"), MYSQL,
    )

    @property
    def is_primary(self):
        return self.slot in (1,8)

    slot: Mapped[int] = mapped_column(TINYINT(unsigned=True), unique=True)
    user_id: Mapped[int] = reference()
    appointed_by: Mapped[int | None] = reference()
    appointed_at: Mapped[datetime]


class AdminGrant(Base):
    __tablename__ = "admin_grants"
    __table_args__ = (
        UniqueConstraint("secondary_slot", "permission"), Index(None, "granted_by"), MYSQL,
    )

    secondary_slot: Mapped[int] = reference("admin_slots.id")
    permission: Mapped[str] = mapped_column(String(64))
    granted_by: Mapped[int] = reference()
    granted_at: Mapped[datetime]
