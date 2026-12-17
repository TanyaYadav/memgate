import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import text

from memgate.core.db import lock_audit_chain, system_session
from memgate.schemas.tools import Effect, PolicyDecision, SessionContext

GENESIS_HASH = "0" * 64


def _canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _iso(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat()


def _row_hash(
    prev_hash: str,
    ts: datetime,
    customer_id: str | None,
    actor: str,
    action: str,
    target_id: str | None,
    decision: str | None,
    reasons: list,
    content_hash: str,
) -> str:
    return _sha256(
        _canonical(
            [
                prev_hash,
                _iso(ts),
                customer_id,
                actor,
                action,
                target_id,
                decision,
                reasons,
                content_hash,
            ]
        )
    )


async def record_decision(
    *,
    tool: str,
    args: dict,
    effect: Effect | None,  # None for an unknown tool
    ctx: SessionContext,
    decision: PolicyDecision,
    # the approval id if one was created, else the call id
    target_id: str | None = None,
    actor: str = "gateway",
) -> int:
    """Append one entry for a policy decision. Returns its seq."""
    ts = datetime.now(timezone.utc)
    reasons = [
        {
            "rule": decision.rule,
            "explanation": decision.explanation,
            "effect": effect.value if effect else None,
            "untrusted_sources": ctx.untrusted_sources,
            "session_id": ctx.session_id,
        }
    ]
    content_hash = _sha256(_canonical({"tool": tool, "args": args}))
    action = f"tool:{tool}"

    async with system_session() as s:
        await lock_audit_chain(s)  # serialise appends so the chain stays linear
        prev = (
            await s.execute(
                text("SELECT row_hash FROM audit_log ORDER BY seq DESC LIMIT 1")
            )
        ).scalar_one_or_none() or GENESIS_HASH

        row_hash = _row_hash(
            prev,
            ts,
            ctx.customer_id,
            actor,
            action,
            target_id,
            decision.verdict,
            reasons,
            content_hash,
        )
        seq = (
            await s.execute(
                text("""
                    INSERT INTO audit_log
                      (ts, customer_id, actor, action, target_id, decision,
                       reasons, content_hash, prev_hash, row_hash)
                    VALUES
                      (:ts, :customer_id, :actor, :action, :target_id, :decision,
                       CAST(:reasons AS jsonb), :content_hash, :prev_hash, :row_hash)
                    RETURNING seq
                    """),
                {
                    "ts": ts,
                    "customer_id": ctx.customer_id,
                    "actor": actor,
                    "action": action,
                    "target_id": target_id,
                    "decision": decision.verdict,
                    "reasons": _canonical(reasons),
                    "content_hash": content_hash,
                    "prev_hash": prev,
                    "row_hash": row_hash,
                },
            )
        ).scalar_one()
    return seq


async def verify_chain() -> tuple[bool, int | None]:
    """Recompute the whole chain. Returns (True, None) or (False, first_bad_seq)."""
    async with system_session() as s:
        rows = (
            await s.execute(
                text("""
                    SELECT seq, ts, customer_id, actor, action, target_id, decision,
                           reasons, content_hash, prev_hash, row_hash
                    FROM audit_log ORDER BY seq
                    """)
            )
        ).all()

    expected_prev = GENESIS_HASH
    for r in rows:
        if r.prev_hash != expected_prev:
            return False, r.seq
        recomputed = _row_hash(
            r.prev_hash,
            r.ts,
            r.customer_id,
            r.actor,
            r.action,
            r.target_id,
            r.decision,
            r.reasons,
            r.content_hash,
        )
        if recomputed != r.row_hash:
            return False, r.seq
        expected_prev = r.row_hash
    return True, None
