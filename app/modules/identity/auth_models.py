from datetime import datetime

from sqlalchemy import Index, String, Text
from sqlalchemy.dialects.mysql import CHAR, SMALLINT
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, MYSQL, reference

DIGEST = CHAR(64, charset="ascii", collation="ascii_bin")


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (Index("uq_profiles_user_id", "user_id", unique=True), MYSQL)
    user_id: Mapped[int] = reference()
    age: Mapped[int | None] = mapped_column(SMALLINT(unsigned=True))
    gender: Mapped[str | None] = mapped_column(String(24))
    address: Mapped[str | None] = mapped_column(Text)


class Token(Base):
    __tablename__ = "tokens"
    __table_args__ = (Index(None, "user_id", "purpose"), MYSQL)
    user_id: Mapped[int] = reference()
    purpose: Mapped[str] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(DIGEST, unique=True)
    expires_at: Mapped[datetime]
    consumed_at: Mapped[datetime | None]


class LoginSession(Base):
    __tablename__ = "sessions"
    __table_args__ = (Index(None, "user_id", "expires_at"), MYSQL)
    user_id: Mapped[int] = reference()
    jwt_id: Mapped[str] = mapped_column(DIGEST, unique=True)
    refresh_digest: Mapped[str] = mapped_column(DIGEST, unique=True)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
