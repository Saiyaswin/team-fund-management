from datetime import datetime
from sqlalchemy import Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base, MYSQL, reference


class Conversation(Base):
    __tablename__ = "member_queries"
    __table_args__ = (Index(None, "member", "updated_at"), MYSQL)
    member: Mapped[int] = reference()
    subject: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(12))
    updated_at: Mapped[datetime]


class Message(Base):
    __tablename__ = "query_messages"
    __table_args__ = (Index(None, "thread", "id"), MYSQL)
    thread: Mapped[int] = reference("member_queries.id")
    sender: Mapped[int] = reference()
    body: Mapped[str] = mapped_column(String(1500))
    created_at: Mapped[datetime]


class Seen(Base):
    __tablename__ = "query_reads"
    __table_args__ = (UniqueConstraint("thread","reader"), MYSQL)
    thread: Mapped[int] = reference("member_queries.id")
    reader: Mapped[int] = reference()
    latest: Mapped[int] = reference("query_messages.id")
