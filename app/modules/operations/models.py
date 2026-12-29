from datetime import datetime, date
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy import ForeignKey, JSON, LargeBinary, String, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base, reference, MYSQL


class Plan(Base):
    __tablename__="reminder_plans"
    __table_args__=MYSQL
    actor: Mapped[int]=reference()
    days: Mapped[list]=mapped_column(JSON)
    clock: Mapped[str]=mapped_column(String(5))
    active: Mapped[bool]
    created_at: Mapped[datetime]


class Delivery(Base):
    __tablename__="deliveries"
    __table_args__=(UniqueConstraint("recipient","event_key","channel"),Index(None,"state","due"),MYSQL)
    recipient: Mapped[int]=reference()
    obligation: Mapped[int|None]=reference("obligations.id")
    event_key: Mapped[str]=mapped_column(String(160))
    channel: Mapped[str]=mapped_column(String(12))
    scheduled: Mapped[date]
    due: Mapped[datetime]
    state: Mapped[str]=mapped_column(String(16))
    attempts: Mapped[int]=mapped_column(default=0)
    sent_at: Mapped[datetime|None]


class Attempt(Base):
    __tablename__="delivery_attempts"
    __table_args__=(UniqueConstraint("delivery","number"),MYSQL)
    delivery: Mapped[int]=reference("deliveries.id")
    number: Mapped[int]
    result: Mapped[str]=mapped_column(String(16))
    tried_at: Mapped[datetime]


class Batch(Base):
    __tablename__="import_batches"
    __table_args__=MYSQL
    digest: Mapped[str]=mapped_column(String(64),unique=True)
    submitted_by: Mapped[int]=reference()
    created_at: Mapped[datetime]
    confirmed_at: Mapped[datetime|None]
    confirmed_by: Mapped[int|None]=reference()
    row_count: Mapped[int]
    encrypted: Mapped[bytes]=mapped_column(LargeBinary)


class Imported(Base):
    __tablename__="import_rows"
    __table_args__=(UniqueConstraint("batch","row_no"),MYSQL)
    batch: Mapped[int]=reference("import_batches.id")
    row_no: Mapped[int]
    fingerprint: Mapped[str]=mapped_column(String(64),unique=True)
    business_key: Mapped[str]=mapped_column(String(64),unique=True)

class HistoricalRecord(Base):
    __tablename__ = "historical_records"
    __table_args__ = MYSQL
    source: Mapped[str] = mapped_column(String(64), unique=True)
    member: Mapped[int | None] = reference()
    actor: Mapped[int] = reference()
    journal: Mapped[int | None] = mapped_column(BIGINT(unsigned=True), ForeignKey("journals.id"), unique=True)
    created_at: Mapped[datetime]
    encrypted: Mapped[bytes] = mapped_column(LargeBinary)


class HistoricalPeriod(Base):
    __tablename__="historical_periods"
    __table_args__=MYSQL
    id=None  # This projection uses its historical source as the primary key.
    source: Mapped[str]=mapped_column(String(64),ForeignKey("historical_records.source"),primary_key=True)
    member: Mapped[int]=reference()
    starts: Mapped[date | None]
    ends: Mapped[date | None]
    cancels: Mapped[str | None]=mapped_column(String(64),ForeignKey("historical_periods.source"),unique=True)
