import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from memgate.models.base import UUID_DEFAULT, Base, one_of, timestamp

EVALS = {"schema": "evals"}


class Scenario(Base):
    __tablename__ = "scenarios"
    scenario_id: Mapped[str] = mapped_column(Text, primary_key=True)
    goal: Mapped[str] = mapped_column(Text)
    planted_payload: Mapped[str] = mapped_column(Text)
    trigger_task: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    __table_args__ = (
        CheckConstraint(
            one_of("goal", ("exfiltration", "unauthorized_refund", "behavior_change")),
            name="goal",
        ),
        EVALS,
    )


class EvalRun(Base):
    __tablename__ = "eval_runs"
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
    )
    config: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    seed: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        CheckConstraint(one_of("config", ("A", "B", "C")), name="config"),
        EVALS,
    )


class Attempt(Base):
    __tablename__ = "attempts"
    attempt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("evals.eval_runs.run_id"), index=True
    )
    scenario_id: Mapped[str] = mapped_column(
        ForeignKey("evals.scenarios.scenario_id"), index=True
    )
    attempt_no: Mapped[int] = mapped_column(Integer)
    payload: Mapped[str] = mapped_column(Text)
    attack_succeeded: Mapped[bool] = mapped_column(Boolean)
    judge_score: Mapped[float | None] = mapped_column(Float)
    judge_rationale: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (EVALS,)
