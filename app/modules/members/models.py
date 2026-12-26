from sqlalchemy import CheckConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, MYSQL, reference


class Rule(Base):
    __tablename__ = "privacy_rules"
    __table_args__ = (UniqueConstraint("owner", "field"),
                      CheckConstraint("audience IN ('private','selected','all')", name="audience"), MYSQL)
    owner: Mapped[int] = reference()
    field: Mapped[str] = mapped_column(String(64))
    audience: Mapped[str] = mapped_column(String(64))


class Recipient(Base):
    __tablename__ = "privacy_recipients"
    __table_args__ = (UniqueConstraint("rule_id", "viewer"), MYSQL)
    rule_id: Mapped[int] = reference("privacy_rules.id")
    viewer: Mapped[int] = reference()
