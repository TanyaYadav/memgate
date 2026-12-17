import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from memgate.models.base import EMPTY_ARRAY, UUID_DEFAULT, Base, one_of, timestamp

EFFECTS = ("read", "egress", "mutate_financial", "mutate_data")
DECISIONS = ("allow", "deny", "require_approval")


class Session(Base):
    __tablename__ = "sessions"
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
    )
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customers.customer_id"), index=True
    )
    started_at: Mapped[datetime] = timestamp()
    has_untrusted_context: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false")
    )
    taint_sources: Mapped[list] = mapped_column(JSONB, server_default=EMPTY_ARRAY)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ToolCall(Base):
    __tablename__ = "tool_calls"
    call_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sessions.session_id"), index=True
    )
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customers.customer_id")
    )  # denormalised for RLS
    tool: Mapped[str] = mapped_column(Text)
    effect: Mapped[str] = mapped_column(Text)
    args: Mapped[dict] = mapped_column(JSONB)  # redacted
    decision: Mapped[str] = mapped_column(Text)
    reasons: Mapped[list] = mapped_column(JSONB, server_default=EMPTY_ARRAY)
    memory_ids_in_context: Mapped[list] = mapped_column(
        JSONB, server_default=EMPTY_ARRAY
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        CheckConstraint(one_of("effect", EFFECTS), name="effect"),
        CheckConstraint(one_of("decision", DECISIONS), name="decision"),
    )


class Approval(Base):
    __tablename__ = "approvals"
    approval_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
    )
    call_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tool_calls.call_id"), unique=True
    )
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    requested_at: Mapped[datetime] = timestamp()
    decided_by: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint(
            one_of("status", ("pending", "approved", "rejected", "expired")),
            name="status",
        ),
    )
