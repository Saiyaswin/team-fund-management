from datetime import date, datetime
from sqlalchemy import CheckConstraint, LargeBinary, String, UniqueConstraint, Index
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, MYSQL, reference


class Receiver(Base):
    """Immutable versions. The highest committed id is the single current receiver."""
    __tablename__="upi_receivers"
    __table_args__=MYSQL
    details: Mapped[bytes]=mapped_column(LargeBinary)
    configured_by: Mapped[int]=reference()
    created_at: Mapped[datetime]


class Submission(Base):
    __tablename__="upi_submissions"
    __table_args__=(UniqueConstraint("order_id"), UniqueConstraint("utr"),
                    Index(None,"status","member"),
                    CheckConstraint("status IN ('PENDING','APPROVED','REJECTED')",name="status"),MYSQL)
    order_id: Mapped[int]=reference("payment_orders.id")
    receiver_id: Mapped[int]=reference("upi_receivers.id")
    member: Mapped[int]=reference()
    utr: Mapped[str]=mapped_column(String(12))
    paid_on: Mapped[date]
    screenshot: Mapped[bytes]=mapped_column(LargeBinary().with_variant(MEDIUMBLOB(),"mysql"),deferred=True)
    status: Mapped[str]=mapped_column(String(12))
    submitted_at: Mapped[datetime]
    reviewed_at: Mapped[datetime|None]
    reviewer: Mapped[int|None]=reference()
    reason: Mapped[str|None]=mapped_column(String(240))
