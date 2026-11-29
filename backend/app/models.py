from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.enums import Status


class Application(Base):
    """One job application. Company/role are stored raw and normalized (for matching)."""

    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    company: Mapped[str] = mapped_column(String(200))
    company_norm: Mapped[str] = mapped_column(String(200), index=True)
    role: Mapped[str | None] = mapped_column(String(300))
    role_norm: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(32), default=Status.WAITING, index=True)
    # True when we saw a rejection/interview/etc. with no confirmation email (they applied earlier).
    inferred: Mapped[bool] = mapped_column(Boolean, default=False)
    applied_at: Mapped[datetime | None]
    last_activity_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    emails: Mapped[list["Email"]] = relationship(back_populates="application")
    events: Mapped[list["Event"]] = relationship(back_populates="application", order_by="Event.occurred_at")


class Email(Base):
    """Metadata and classification of one email. The body is deliberately not stored."""

    __tablename__ = "emails"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[str] = mapped_column(String(500), unique=True)
    subject: Mapped[str] = mapped_column(String(1000), default="")
    sender: Mapped[str] = mapped_column(String(500), default="")
    received_at: Mapped[datetime] = mapped_column(index=True)
    # Column is "email_group" because GROUP is an SQL keyword.
    group: Mapped[str] = mapped_column("email_group", String(32), index=True)
    signal: Mapped[str] = mapped_column(String(32))
    classified_by: Mapped[str] = mapped_column(String(16))
    company: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str | None] = mapped_column(String(300))
    # Set when several applications could match and the email names no role: never guess.
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    application: Mapped[Application | None] = relationship(back_populates="emails")


class Event(Base):
    """A timeline entry on an application (applied, rejected, interview, ...)."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    email_id: Mapped[int | None] = mapped_column(ForeignKey("emails.id", ondelete="SET NULL"))
    signal: Mapped[str] = mapped_column(String(32))
    occurred_at: Mapped[datetime]
    note: Mapped[str | None] = mapped_column(Text)

    application: Mapped[Application] = relationship(back_populates="events")


class LlmCall(Base):
    """Log of every Claude call: tokens, latency, whether the output validated."""

    __tablename__ = "llm_calls"
    __table_args__ = (Index("ix_llm_calls_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email_id: Mapped[int | None] = mapped_column(ForeignKey("emails.id", ondelete="SET NULL"))
    message_id: Mapped[str | None] = mapped_column(String(500))
    model: Mapped[str] = mapped_column(String(100))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    valid: Mapped[bool] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
