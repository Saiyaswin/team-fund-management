from datetime import datetime

from sqlalchemy import JSON, Index, String
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import MYSQL, Base, reference


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index(None, "entity", "entity_id"), Index(None, "actor", "occurred_at"), MYSQL)

    actor: Mapped[int | None] = reference()
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[int] = mapped_column(BIGINT(unsigned=True))
    request_key: Mapped[str] = mapped_column(String(191))
    changes: Mapped[dict] = mapped_column(JSON(none_as_null=True))
    occurred_at: Mapped[datetime]


class Setting(Base):
    __tablename__ = "settings"
    __table_args__ = (Index(None, "updated_by"), MYSQL)

    name: Mapped[str] = mapped_column(String(64), unique=True)
    value: Mapped[dict] = mapped_column(JSON(none_as_null=True))
    updated_by: Mapped[int] = reference()
    updated_at: Mapped[datetime]
