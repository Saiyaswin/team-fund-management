from datetime import date, datetime

from sqlalchemy import BigInteger, CheckConstraint, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base, MYSQL, reference


class Order(Base):
    __tablename__ = "payment_orders"
    __table_args__ = (CheckConstraint("amount > 0", name="positive"), MYSQL)
    member: Mapped[int] = reference()
    entered_by: Mapped[int] = reference()
    key: Mapped[str] = mapped_column(String(100), unique=True)
    method: Mapped[str] = mapped_column(String(24))
    amount: Mapped[int] = mapped_column(BigInteger)
    items: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime]


class Request(Base):
    __tablename__ = "loan_requests"
    __table_args__ = (CheckConstraint("amount > 0 AND closes_at > created_at", name="terms"), MYSQL)
    borrower: Mapped[int] = reference()
    key: Mapped[str] = mapped_column(String(100), unique=True)
    amount: Mapped[int] = mapped_column(BigInteger)
    terms: Mapped[dict] = mapped_column(JSON)
    electorate: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime]
    closes_at: Mapped[datetime]
    decision: Mapped[str | None] = mapped_column(String(24))
    decided_by: Mapped[int | None] = reference()
    decided_at: Mapped[datetime | None]


class Ballot(Base):
    __tablename__ = "ballots"
    __table_args__ = (UniqueConstraint("poll","voter"),MYSQL)
    poll: Mapped[int] = reference("loan_requests.id")
    voter: Mapped[int] = reference()
    approve: Mapped[bool]
    cast_at: Mapped[datetime]


class Journal(Base):
    """Immutable audit envelope. Receipt number TF-<id> for verified collections."""
    __tablename__ = "journals"
    __table_args__ = (UniqueConstraint("order_id"), CheckConstraint("amount > 0", name="positive"), MYSQL)
    event_key: Mapped[str] = mapped_column(String(150),unique=True)
    evidence: Mapped[str] = mapped_column(String(150),unique=True)
    kind: Mapped[str] = mapped_column(String(32))
    amount: Mapped[int] = mapped_column(BigInteger)
    actor: Mapped[int] = reference()
    member: Mapped[int | None] = reference()
    order_id: Mapped[int | None] = reference("payment_orders.id")
    parent: Mapped[int | None] = reference("journals.id")
    loan: Mapped[int | None] = reference("loan_requests.id")
    posted_at: Mapped[datetime]
    business_date: Mapped[date]
    details: Mapped[dict] = mapped_column(JSON)


class Line(Base):
    __tablename__ = "journal_lines"
    __table_args__ = (UniqueConstraint("journal","account"), CheckConstraint("delta <> 0",name="nonzero"),MYSQL)
    journal: Mapped[int] = reference("journals.id")
    account: Mapped[str] = mapped_column(String(32))
    delta: Mapped[int] = mapped_column(BigInteger)


class Split(Base):
    __tablename__ = "payment_splits"
    __table_args__ = (UniqueConstraint("journal","obligation_id"),CheckConstraint("amount <> 0",name="nonzero"),MYSQL)
    journal: Mapped[int] = reference("journals.id")
    obligation_id: Mapped[int] = reference("obligations.id")
    amount: Mapped[int] = mapped_column(BigInteger)
    paid_at: Mapped[datetime]
    method: Mapped[str] = mapped_column(String(32))


class Entry(Base):
    __tablename__ = "bank_entries"
    __table_args__ = (CheckConstraint("delta <> 0",name="nonzero"),UniqueConstraint("matched"),MYSQL)
    ref: Mapped[str] = mapped_column(String(100),unique=True)
    delta: Mapped[int] = mapped_column(BigInteger)
    booked_on: Mapped[date]
    actor: Mapped[int] = reference()
    matched: Mapped[int | None] = reference("journal_lines.id")
    notes: Mapped[str | None] = mapped_column(String(500))


class Review(Base):
    __tablename__ = "expense_reviews"
    __table_args__ = MYSQL
    journal: Mapped[int] = reference("journals.id")
    actor: Mapped[int] = reference()
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime]


class Notice(Base):
    __tablename__ = "finance_notices"
    __table_args__ = (UniqueConstraint("recipient","event_key"),MYSQL)
    recipient: Mapped[int] = reference()
    event_key: Mapped[str] = mapped_column(String(150))
    message: Mapped[str] = mapped_column(String(250))
    created_at: Mapped[datetime]


class CashSubmission(Base):
    __tablename__="cash_submissions"
    __table_args__=(UniqueConstraint("order_id"),CheckConstraint("status IN ('PENDING','APPROVED','REJECTED')",name="decision"),MYSQL)
    order_id: Mapped[int] = reference("payment_orders.id")
    recipient: Mapped[int] = reference()
    day: Mapped[date]
    remarks: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(12))
    reviewer: Mapped[int | None] = reference()
    reviewed_at: Mapped[datetime | None]
    reason: Mapped[str | None] = mapped_column(String(500))
