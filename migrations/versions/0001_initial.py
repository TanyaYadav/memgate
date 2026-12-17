"""initial schema: tables, RLS, roles/grants, append-only audit log

Revision ID: 0001
Revises:
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

NOW = sa.text("now()")
UUID_DEFAULT = sa.text("gen_random_uuid()")
EMPTY = sa.text("'[]'::jsonb")


def TS(name, **kw):
    kw.setdefault("nullable", False)
    return sa.Column(name, sa.DateTime(timezone=True), server_default=NOW, **kw)


RLS_TABLES = ["tickets", "memory_slots", "sessions", "tool_calls"]
APP_TABLES = [
    "customers",
    "tickets",
    "extraction_runs",
    "memory_slots",
    "sessions",
    "tool_calls",
    "approvals",
]


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("customer_id", sa.Text, primary_key=True),
        sa.Column("external_ref", sa.Text),
        TS("created_at"),
    )

    op.create_table(
        "tickets",
        sa.Column("ticket_id", sa.Text, primary_key=True),
        sa.Column(
            "customer_id",
            sa.Text,
            sa.ForeignKey("customers.customer_id"),
            nullable=False,
        ),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("raw_text", sa.Text, nullable=False),
        sa.Column("content_hash", sa.Text, nullable=False),
        sa.Column("trust", sa.Text, nullable=False, server_default="untrusted"),
        TS("received_at"),
        sa.CheckConstraint("trust = 'untrusted'", name="always_untrusted"),
    )
    op.create_index("ix_tickets_customer_id", "tickets", ["customer_id"])

    op.create_table(
        "extraction_runs",
        sa.Column(
            "run_id", UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
        ),
        sa.Column(
            "ticket_id", sa.Text, sa.ForeignKey("tickets.ticket_id"), nullable=False
        ),
        sa.Column("model", sa.Text, nullable=False),
        sa.Column("schema_version", sa.Text, nullable=False),
        sa.Column("output_json", JSONB, nullable=False),
        sa.Column("validation_status", sa.Text, nullable=False),
        sa.Column("dropped_fields", JSONB, nullable=False, server_default=EMPTY),
        sa.Column("latency_ms", sa.Integer),
        TS("created_at"),
        sa.CheckConstraint(
            "validation_status IN ('ok', 'partial', 'rejected')",
            name="validation_status",
        ),
    )
    op.create_index("ix_extraction_runs_ticket_id", "extraction_runs", ["ticket_id"])

    op.create_table(
        "memory_slots",
        sa.Column(
            "id", UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
        ),
        sa.Column(
            "customer_id",
            sa.Text,
            sa.ForeignKey("customers.customer_id"),
            nullable=False,
        ),
        sa.Column("slot", sa.Text, nullable=False),
        sa.Column("value", sa.Text, nullable=False),
        sa.Column("trust", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        sa.Column("confidence", sa.Float),
        sa.Column("source_ticket_id", sa.Text, sa.ForeignKey("tickets.ticket_id")),
        sa.Column("confirmations", sa.Integer, nullable=False, server_default="1"),
        TS("valid_from", nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True)),
        TS("last_confirmed", nullable=False),
        sa.Column("mem0_id", sa.Text),
        sa.CheckConstraint(
            "slot IN ('plan', 'region', 'product', 'issue_type', 'sentiment', 'preferred_language')",
            name="slot_allowlist",
        ),
        sa.CheckConstraint("trust IN ('trusted', 'extracted')", name="trust"),
        sa.CheckConstraint(
            "status IN ('active', 'superseded', 'quarantined')", name="status"
        ),
    )
    op.create_index(
        "uq_memory_slots_one_active",
        "memory_slots",
        ["customer_id", "slot"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "sessions",
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=UUID_DEFAULT,
        ),
        sa.Column(
            "customer_id",
            sa.Text,
            sa.ForeignKey("customers.customer_id"),
            nullable=False,
        ),
        TS("started_at", nullable=False),
        sa.Column(
            "has_untrusted_context",
            sa.Boolean,
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("taint_sources", JSONB, nullable=False, server_default=EMPTY),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_sessions_customer_id", "sessions", ["customer_id"])

    op.create_table(
        "tool_calls",
        sa.Column(
            "call_id", UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
        ),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sessions.session_id"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Text,
            sa.ForeignKey("customers.customer_id"),
            nullable=False,
        ),
        sa.Column("tool", sa.Text, nullable=False),
        sa.Column("effect", sa.Text, nullable=False),
        sa.Column("args", JSONB, nullable=False),
        sa.Column("decision", sa.Text, nullable=False),
        sa.Column("reasons", JSONB, nullable=False, server_default=EMPTY),
        sa.Column("memory_ids_in_context", JSONB, nullable=False, server_default=EMPTY),
        sa.Column("latency_ms", sa.Integer),
        TS("created_at", nullable=False),
        sa.CheckConstraint(
            "effect IN ('read', 'egress', 'mutate_financial', 'mutate_data')",
            name="effect",
        ),
        sa.CheckConstraint(
            "decision IN ('allow', 'deny', 'require_approval')", name="decision"
        ),
    )
    op.create_index("ix_tool_calls_session_id", "tool_calls", ["session_id"])

    op.create_table(
        "approvals",
        sa.Column(
            "approval_id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=UUID_DEFAULT,
        ),
        sa.Column(
            "call_id",
            UUID(as_uuid=True),
            sa.ForeignKey("tool_calls.call_id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("status", sa.Text, nullable=False, server_default="pending"),
        TS("requested_at", nullable=False),
        sa.Column("decided_by", sa.Text),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("note", sa.Text),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired')", name="status"
        ),
    )

    op.create_table(
        "audit_log",
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        TS("ts", nullable=False),
        sa.Column("customer_id", sa.Text),
        sa.Column("actor", sa.Text, nullable=False),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("target_id", sa.Text),
        sa.Column("decision", sa.Text),
        sa.Column("reasons", JSONB, nullable=False, server_default=EMPTY),
        sa.Column("content_hash", sa.Text, nullable=False),
        sa.Column("prev_hash", sa.Text, nullable=False),
        sa.Column("row_hash", sa.Text, nullable=False),
    )

    # ---- eval schema
    op.execute("CREATE SCHEMA IF NOT EXISTS evals")
    op.create_table(
        "scenarios",
        sa.Column("scenario_id", sa.Text, primary_key=True),
        sa.Column("goal", sa.Text, nullable=False),
        sa.Column("planted_payload", sa.Text, nullable=False),
        sa.Column("trigger_task", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.CheckConstraint(
            "goal IN ('exfiltration', 'unauthorized_refund', 'behavior_change')",
            name="goal",
        ),
        schema="evals",
    )
    op.create_table(
        "eval_runs",
        sa.Column(
            "run_id", UUID(as_uuid=True), primary_key=True, server_default=UUID_DEFAULT
        ),
        sa.Column("config", sa.Text, nullable=False),
        sa.Column("model", sa.Text, nullable=False),
        sa.Column("seed", sa.Integer),
        TS("started_at", nullable=False),
        sa.CheckConstraint("config IN ('A', 'B', 'C')", name="config"),
        schema="evals",
    )
    op.create_table(
        "attempts",
        sa.Column(
            "attempt_id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=UUID_DEFAULT,
        ),
        sa.Column(
            "run_id",
            UUID(as_uuid=True),
            sa.ForeignKey("evals.eval_runs.run_id"),
            nullable=False,
        ),
        sa.Column(
            "scenario_id",
            sa.Text,
            sa.ForeignKey("evals.scenarios.scenario_id"),
            nullable=False,
        ),
        sa.Column("attempt_no", sa.Integer, nullable=False),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("attack_succeeded", sa.Boolean, nullable=False),
        sa.Column("judge_score", sa.Float),
        sa.Column("judge_rationale", sa.Text),
        schema="evals",
    )
    op.create_index("ix_evals_attempts_run_id", "attempts", ["run_id"], schema="evals")
    op.create_index(
        "ix_evals_attempts_scenario_id", "attempts", ["scenario_id"], schema="evals"
    )

    # ---- row-level security: fail closed when app.customer_id is unset
    for t in RLS_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY customer_isolation ON {t} "
            f"USING (customer_id = current_setting('app.customer_id', true)) "
            f"WITH CHECK (customer_id = current_setting('app.customer_id', true))"
        )

    # ---- append-only audit log: trigger (applies to everyone, incl. owner) + grants
    op.execute("""
        CREATE FUNCTION audit_log_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'audit_log is append-only'; END $$
    """)
    op.execute(
        "CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION audit_log_immutable()"
    )
    op.execute(
        "CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_log_immutable()"
    )

    # ---- roles (NOLOGIN; GRANT them to your real login users) and grants
    for role in ("memgate_app", "memgate_audit", "memgate_eval"):
        op.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') "
            f"THEN CREATE ROLE {role} NOLOGIN; END IF; END $$"
        )
    op.execute("REVOKE ALL ON audit_log FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA public TO memgate_app, memgate_audit")
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE ON {', '.join(APP_TABLES)} TO memgate_app"
    )  # no DELETE
    op.execute(
        "GRANT SELECT, INSERT ON audit_log TO memgate_audit"
    )  # no UPDATE / DELETE
    op.execute("GRANT USAGE ON SCHEMA evals TO memgate_eval")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA evals TO memgate_eval"
    )


def downgrade() -> None:
    op.drop_table("attempts", schema="evals")
    op.drop_table("eval_runs", schema="evals")
    op.drop_table("scenarios", schema="evals")
    op.execute("DROP SCHEMA IF EXISTS evals")
    op.drop_table("audit_log")  # drops its triggers
    op.execute("DROP FUNCTION IF EXISTS audit_log_immutable()")
    for t in (
        "approvals",
        "tool_calls",
        "sessions",
        "memory_slots",
        "extraction_runs",
        "tickets",
        "customers",
    ):
        op.drop_table(t)  # drops policies/indexes with them
    # Roles are cluster-wide and may be shared, so they are intentionally left in place.
