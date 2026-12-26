from datetime import UTC, datetime

from sqlalchemy import MetaData, TypeDecorator
from sqlalchemy.dialects.mysql import BIGINT, DATETIME
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class UTCInstant(TypeDecorator):
    """MySQL DATETIME stores the UTC wall time without tzinfo."""
    impl = DATETIME
    cache_ok = True

    def __init__(self):
        super().__init__(fsp=6)

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("An aware datetime is required")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        return None if value is None else value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "pk": "pk_%(table_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s",
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
    })
    type_annotation_map = {datetime: UTCInstant}
    id: Mapped[int] = mapped_column(BIGINT(unsigned=True), primary_key=True)


MYSQL = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci")


def reference(target: str = "users.id"):
    from sqlalchemy import ForeignKey
    return mapped_column(BIGINT(unsigned=True), ForeignKey(target, ondelete="RESTRICT"))
