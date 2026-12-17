"""SQLAlchemy tables. Schema changes go through Alembic migrations (migrations/versions)."""

from memgate.models.audit import AuditLog
from memgate.models.base import Base
from memgate.models.evals import Attempt, EvalRun, Scenario
from memgate.models.memory import MemorySlot
from memgate.models.sessions import Approval, Session, ToolCall
from memgate.models.tickets import Customer, ExtractionRun, Ticket

__all__ = [
    "Approval",
    "Attempt",
    "AuditLog",
    "Base",
    "Customer",
    "EvalRun",
    "ExtractionRun",
    "MemorySlot",
    "Scenario",
    "Session",
    "Ticket",
    "ToolCall",
]
