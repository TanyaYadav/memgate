import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from memgate.models.base import NOW, UUID_DEFAULT, Base, one_of

SLOTS = ("plan", "region", "product", "issue_type", "sentiment", "preferred_language")


class MemorySlot(Base):
    """Typed facts: source of truth for the slot design. mem0_id links to the mem0/Qdrant entry."""

    __tablename__ = "memory_slots"
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
    )
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id"))
    slot: Mapped[str] = mapped_column(Text)
    value: Mapped[str] = mapped_column(Text)
    trust: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    confidence: Mapped[float | None] = mapped_column(Float)
    source_ticket_id: Mapped[str | None] = mapped_column(
        ForeignKey("tickets.ticket_id")
    )
    confirmations: Mapped[int] = mapped_column(Integer, server_default="1")
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=NOW
    )
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_confirmed: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=NOW
    )
    mem0_id: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint(one_of("slot", SLOTS), name="slot_allowlist"),
        CheckConstraint(one_of("trust", ("trusted", "extracted")), name="trust"),
        CheckConstraint(
            one_of("status", ("active", "superseded", "quarantined")), name="status"
        ),
        # at most one active value per (customer, slot)
        Index(
            "uq_memory_slots_one_active",
            "customer_id",
            "slot",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )
