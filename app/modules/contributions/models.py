from datetime import date, datetime

from sqlalchemy import BigInteger, CheckConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, MYSQL, reference


class Policy(Base):
    __tablename__ = "contribution_policy"
    __table_args__ = (CheckConstraint("singleton = 1", name="one"), MYSQL)
    singleton: Mapped[int] = mapped_column(unique=True, default=1)
    start: Mapped[date]
    admins_pay: Mapped[bool]
    join_month: Mapped[bool]
    approved_by: Mapped[int] = reference()
    created_at: Mapped[datetime]


class Rate(Base):
    __tablename__ = "rates"
    __table_args__ = (CheckConstraint("amount > 0", name="positive"), MYSQL)
    effective_month: Mapped[date] = mapped_column(unique=True)
    amount: Mapped[int] = mapped_column(BigInteger)
    set_by: Mapped[int] = reference()
    created_at: Mapped[datetime]


class Cycle(Base):
    __tablename__ = "cycles"
    __table_args__ = MYSQL
    month: Mapped[date] = mapped_column(unique=True)
    rate_id: Mapped[int] = reference("rates.id")
    created_at: Mapped[datetime]


class Obligation(Base):
    __tablename__ = "obligations"
    __table_args__ = (UniqueConstraint("cycle_id", "member"), Index(None, "member", "cycle_id"),
                      CheckConstraint("due > 0", name="positive"), MYSQL)
    cycle_id: Mapped[int] = reference("cycles.id")
    member: Mapped[int] = reference()
    due: Mapped[int] = mapped_column(BigInteger)


class Settlement(Base):
    """Read-only allocation feed. No runtime writer until verified TeamPay posting."""
    __tablename__ = "verified_allocations"
    __table_args__ = (UniqueConstraint("source", "obligation_id"),
                      CheckConstraint("amount > 0", name="positive"), MYSQL)
    obligation_id: Mapped[int] = reference("obligations.id")
    source: Mapped[str] = mapped_column(String(128))
    amount: Mapped[int] = mapped_column(BigInteger)
    paid_at: Mapped[datetime]
    method: Mapped[str] = mapped_column(String(64))
