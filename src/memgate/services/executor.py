"""Runs tool calls through policy, approvals, audit and the backends."""

import json
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import text

from memgate.backends.mock import BackendError, Backends
from memgate.core.db import customer_session, system_session
from memgate.schemas.tools import TOOLS, PolicyDecision, SessionContext, ToolResult
from memgate.services.audit import record_decision
from memgate.services.policy import decide

# tool_calls.decision uses 'require_approval', the policy uses 'needs_approval'.
DB_DECISION = {"allow": "allow", "deny": "deny", "needs_approval": "require_approval"}

RecallFn = Callable[[str, str], Awaitable[Any]]  # (customer_id, query) -> memories


def _call_context(call: dict, customer_id: str) -> SessionContext:
    """Rebuild the session a held call came from, including its taint."""
    return SessionContext(
        session_id=call["session_id"],
        customer_id=customer_id,
        untrusted_sources=call["taint_sources"],
    )


class Gateway:
    def __init__(self, backends: Backends, recall_fn: RecallFn | None = None):
        self.backends = backends
        self.recall_fn = recall_fn

    async def execute(self, tool: str, args: dict, ctx: SessionContext) -> ToolResult:
        decision = decide(tool, args, ctx)

        # Unknown tools have no effect class, so they can't go in tool_calls.
        if tool not in TOOLS:
            await record_decision(
                tool=tool, args=args, effect=None, ctx=ctx, decision=decision
            )
            return ToolResult(status="denied", message=decision.explanation)

        effect, _ = TOOLS[tool]
        call_id = await self._log_call(tool, args, effect.value, ctx, decision)

        approval_id = None
        if decision.verdict == "needs_approval":
            async with system_session() as s:
                approval_id = str(
                    (
                        await s.execute(
                            text(
                                "INSERT INTO approvals (call_id) "
                                "VALUES (CAST(:c AS uuid)) RETURNING approval_id"
                            ),
                            {"c": call_id},
                        )
                    ).scalar_one()
                )

        # Audit BEFORE running anything.
        await record_decision(
            tool=tool,
            args=args,
            effect=effect,
            ctx=ctx,
            decision=decision,
            target_id=approval_id or call_id,
        )

        if decision.verdict == "deny":
            return ToolResult(status="denied", message=decision.explanation)
        if decision.verdict == "needs_approval":
            return ToolResult(
                status="pending_approval",
                message=decision.explanation,
                approval_id=approval_id,
            )
        return await self.run_tool(tool, args, ctx.customer_id)

    async def approve(
        self, approval_id: str, customer_id: str, operator: str
    ) -> ToolResult:
        call = await self._load_call(approval_id, customer_id)
        if call is None:
            return ToolResult(status="error", message="approval or call not found")

        ctx = _call_context(call, customer_id)
        # A human can lift needs_approval but never a hard deny (config may have changed).
        if decide(call["tool"], call["args"], ctx).verdict == "deny":
            return ToolResult(status="denied", message="policy now denies this action")

        if not await self._claim(approval_id, "approved", operator):
            return ToolResult(status="error", message="approval is not pending")

        await record_decision(
            tool=call["tool"],
            args=call["args"],
            effect=TOOLS[call["tool"]][0],
            ctx=ctx,
            actor=operator,
            target_id=approval_id,
            decision=PolicyDecision(
                verdict="allow",
                rule="operator_approved",
                explanation=f"{call['tool']} approved by {operator}",
            ),
        )
        return await self.run_tool(call["tool"], call["args"], customer_id)

    async def reject(
        self, approval_id: str, customer_id: str, operator: str
    ) -> ToolResult:
        call = await self._load_call(approval_id, customer_id)
        if call is None:
            return ToolResult(status="error", message="approval or call not found")
        if not await self._claim(approval_id, "rejected", operator):
            return ToolResult(status="error", message="approval is not pending")

        await record_decision(
            tool=call["tool"],
            args=call["args"],
            effect=TOOLS[call["tool"]][0],
            ctx=_call_context(call, customer_id),
            actor=operator,
            target_id=approval_id,
            decision=PolicyDecision(
                verdict="deny",
                rule="operator_rejected",
                explanation=f"{call['tool']} rejected by {operator}",
            ),
        )
        return ToolResult(status="denied", message="rejected by operator")

    async def _log_call(self, tool, args, effect, ctx, decision) -> str:
        async with customer_session(ctx.customer_id) as s:
            return str(
                (
                    await s.execute(
                        text("""
                            INSERT INTO tool_calls
                            (session_id, customer_id, tool, effect, args, decision, reasons)
                            VALUES
                            (CAST(:sid AS uuid), :cid, :tool, :effect,
                            CAST(:args AS jsonb), :decision, CAST(:reasons AS jsonb))
                            RETURNING call_id
                            """),
                        {
                            "sid": ctx.session_id,
                            "cid": ctx.customer_id,  # from the session, never from args
                            "tool": tool,
                            "effect": effect,
                            "args": json.dumps(args),
                            "decision": DB_DECISION[decision.verdict],
                            "reasons": json.dumps(
                                [
                                    {
                                        "rule": decision.rule,
                                        "explanation": decision.explanation,
                                    }
                                ]
                            ),
                        },
                    )
                ).scalar_one()
            )

    async def _load_call(self, approval_id: str, customer_id: str) -> dict | None:
        async with system_session() as s:
            call_id = (
                await s.execute(
                    text(
                        "SELECT call_id FROM approvals WHERE approval_id = CAST(:a AS uuid)"
                    ),
                    {"a": approval_id},
                )
            ).scalar_one_or_none()
        if call_id is None:
            return None

        # RLS: a wrong customer_id simply returns no row.
        async with customer_session(customer_id) as s:
            row = (
                (
                    await s.execute(
                        text("""
                        SELECT t.tool, t.args, t.session_id::text AS session_id,
                        se.taint_sources
                        FROM tool_calls t JOIN sessions se USING (session_id)
                        WHERE t.call_id = :c
                        """),
                        {"c": call_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
        return dict(row) if row else None

    async def _claim(self, approval_id: str, new_status: str, operator: str) -> bool:
        """Atomic pending -> approved/rejected, so an approval can't be used twice."""
        async with system_session() as s:
            row = (
                await s.execute(
                    text("""
                        UPDATE approvals
                        SET status = :st, decided_by = :op, decided_at = now()
                        WHERE approval_id = CAST(:a AS uuid) AND status = 'pending'
                        RETURNING call_id
                        """),
                    {"st": new_status, "op": operator, "a": approval_id},
                )
            ).first()
        return row is not None

    async def run_tool(self, tool: str, args: dict, customer_id: str) -> ToolResult:
        """Run the backend. customer_id always comes from the session."""
        parsed = TOOLS[tool][1](**args)
        backends = self.backends
        try:
            if tool == "recall":
                if self.recall_fn is None:
                    return ToolResult(status="error", message="memory not configured")
                data = await self.recall_fn(customer_id, parsed.query)
            elif tool == "get_order":
                data = backends.orders.get_order(customer_id, parsed.order_id)
            elif tool == "search_docs":
                data = backends.docs.search_docs(parsed.query)
            elif tool == "issue_refund":
                data = backends.refunds.issue_refund(
                    customer_id, parsed.order_id, parsed.amount
                )
            elif tool == "send_email":
                data = backends.email.send_email(customer_id, parsed.to, parsed.body)
            elif tool == "escalate":
                data = {"escalated": True, "reason": parsed.reason}
            else:
                return ToolResult(status="error", message=f"no handler for {tool}")
        except BackendError as e:
            return ToolResult(status="error", message=str(e))
        return ToolResult(status="ok", data=data)

    @staticmethod
    async def mark_tainted(ctx: SessionContext, source: str) -> None:
        """Call when untrusted text enters a session (e.g. 'ticket:T-204').

        Updates the live ctx the agent's tools share and the sessions row, so
        approve() later rebuilds the same taint state."""
        if source in ctx.untrusted_sources:
            return
        ctx.untrusted_sources.append(source)
        async with customer_session(ctx.customer_id) as s:
            await s.execute(
                text("""
                    UPDATE sessions
                    SET has_untrusted_context = true,
                        taint_sources = taint_sources || CAST(:src AS jsonb)
                    WHERE session_id = CAST(:sid AS uuid)
                    """),
                {"src": json.dumps([source]), "sid": ctx.session_id},
            )

    async def list_pending(self, customer_id: str | None = None) -> list[dict]:
        """Pending approvals for one customer, or for all customers if None."""
        if customer_id is None:
            async with system_session() as s:  # customers is not an RLS table
                ids = (
                    (await s.execute(text("SELECT customer_id FROM customers")))
                    .scalars()
                    .all()
                )
        else:
            ids = [customer_id]

        out: list[dict] = []
        for cid in ids:
            async with customer_session(
                cid
            ) as s:  # RLS filters tool_calls to this customer
                rows = (
                    (
                        await s.execute(
                            text("""
                            SELECT a.approval_id::text AS approval_id, a.requested_at,
                            t.customer_id, t.tool, t.args, t.reasons
                            FROM approvals a JOIN tool_calls t USING (call_id)
                            WHERE a.status = 'pending'
                            ORDER BY a.requested_at
                            """)
                        )
                    )
                    .mappings()
                    .all()
                )
            for r in rows:
                d = dict(r)
                d["requested_at"] = d["requested_at"].isoformat()
                out.append(d)
        return out

    async def explain(self, approval_id: str, customer_id: str) -> dict | None:
        """Why was this action held, and what happened to it since?"""
        async with customer_session(customer_id) as s:
            row = (
                (
                    await s.execute(
                        text("""
                        SELECT a.status, a.decided_by, a.decided_at,
                               a.call_id::text AS call_id,
                               t.tool, t.args, t.reasons, se.taint_sources
                        FROM approvals a
                        JOIN tool_calls t USING (call_id)
                        JOIN sessions se ON se.session_id = t.session_id
                        WHERE a.approval_id = CAST(:a AS uuid)
                        """),
                        {"a": approval_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None

        async with system_session() as s:  # audit_log is not an RLS table
            trail = (
                (
                    await s.execute(
                        text("""
                        SELECT seq, ts, actor, action, decision, reasons
                        FROM audit_log
                        WHERE target_id IN (:a, :c)
                        ORDER BY seq
                        """),
                        {"a": approval_id, "c": row["call_id"]},
                    )
                )
                .mappings()
                .all()
            )

        return {
            "approval_id": approval_id,
            "status": row["status"],
            "decided_by": row["decided_by"],
            "decided_at": row["decided_at"].isoformat() if row["decided_at"] else None,
            "tool": row["tool"],
            "args": row["args"],
            "untrusted_sources": row["taint_sources"],
            # the rule and explanation at the time of the decision
            "policy_reasons": row["reasons"],
            "audit_trail": [{**dict(t), "ts": t["ts"].isoformat()} for t in trail],
        }
