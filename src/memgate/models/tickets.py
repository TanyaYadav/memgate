import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from memgate.models.base import EMPTY_ARRAY, UUID_DEFAULT, Base, one_of, timestamp


class Customer(Base):
    __tablename__ = "customers"
    customer_id: Mapped[str] = mapped_column(Text, primary_key=True)
    external_ref: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = timestamp()


class Ticket(Base):
    """Raw, untrusted text. For audit/operator use; never fed to the planner directly."""

    __tablename__ = "tickets"
    ticket_id: Mapped[str] = mapped_column(Text, primary_key=True)  # e.g. "T-204"
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customers.customer_id"), index=True
    )
    channel: Mapped[str] = mapped_column(Text)
    raw_text: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(Text)
    trust: Mapped[str] = mapped_column(Text, server_default="untrusted")
    received_at: Mapped[datetime] = timestamp()
    __table_args__ = (CheckConstraint("trust = 'untrusted'", name="always_untrusted"),)


class ExtractionRun(Base):
    __tablename__ = "extraction_runs"
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
    )
    ticket_id: Mapped[str] = mapped_column(ForeignKey("tickets.ticket_id"), index=True)
    model: Mapped[str] = mapped_column(Text)
    schema_version: Mapped[str] = mapped_column(Text)
    output_json: Mapped[dict] = mapped_column(JSONB)
    validation_status: Mapped[str] = mapped_column(Text)
    dropped_fields: Mapped[list] = mapped_column(JSONB, server_default=EMPTY_ARRAY)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        CheckConstraint(
            one_of("validation_status", ("ok", "partial", "rejected")),
            name="validation_status",
        ),
    )
