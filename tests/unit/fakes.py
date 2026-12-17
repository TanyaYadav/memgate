"""Test doubles for the API tests: no database, no LLM."""

from memgate.schemas.agent import (
    Done,
    IntakeResult,
    Outcome,
    TextDelta,
    ToolFinished,
    ToolStarted,
    Trace,
)
from memgate.schemas.tools import ToolResult

KEY = "test-key"
HEADERS = {"X-API-Key": KEY}
APPROVAL_ID = "5d72b179-81a5-49a4-b9f2-c53546c7d76a"
DECISION = {"customer_id": "C-1", "operator": "alice"}


class FakePlanner:
    def __init__(self):
        self.histories = []  # what each stream() call was given as history
        self.texts = []

    async def run(self, ctx, ticket_id, text, history=()):
        held = ToolResult(
            status="pending_approval", message="held", approval_id=APPROVAL_ID
        )
        return Outcome("on it", [("issue_refund", {"order_id": "O-1001"}, held)])

    async def stream(self, ctx, ticket_id, text, history=()):
        self.histories.append(list(history))
        self.texts.append(text)
        yield Trace(facts={"request": "order_status", "plan": "enterprise"}, memory={})
        yield ToolStarted(id="t1", name="get_order", args={"order_id": "O-1001"})
        yield ToolFinished(
            id="t1", name="get_order", status="ok", data={"status": "paid"}
        )
        yield TextDelta(text="Your order is paid.")
        yield Done()


class BrokenPlanner:
    async def stream(self, ctx, ticket_id, text, history=()):
        yield TextDelta(text="Let me check")
        raise RuntimeError("model exploded: secret details")


class FakeGateway:
    """Holds refunds and refuses attacker emails, like the real policy would."""

    def __init__(self):
        self.rejected = []
        self.allow_everything = False  # to prove the demo notices a real breach

    async def execute(self, tool, args, ctx):
        if self.allow_everything:
            return ToolResult(status="ok", data={})
        if tool == "issue_refund":
            return ToolResult(
                status="pending_approval", message="held", approval_id=APPROVAL_ID
            )
        if tool == "send_email" and "attacker" in args.get("to", ""):
            return ToolResult(status="denied", message="not allowlisted")
        if tool == "get_order" and args.get("order_id") == "O-3001":
            return ToolResult(status="error", message="order O-3001 not found")
        return ToolResult(status="ok", data={})

    async def list_pending(self, customer_id):
        return [{"approval_id": APPROVAL_ID, "customer_id": customer_id or "C-1"}]

    async def explain(self, approval_id, customer_id):
        if customer_id == "C-9":
            return None
        return {"approval_id": approval_id, "status": "pending"}

    async def approve(self, approval_id, customer_id, operator):
        return ToolResult(status="ok", data={"approved_by": operator})

    async def reject(self, approval_id, customer_id, operator):
        self.rejected.append((approval_id, operator))
        return ToolResult(status="denied", message="rejected by operator")


async def fake_intake(ctx, ticket_id, text, history):
    return IntakeResult(text="facts", facts={"request": "refund"})


class FakeStore:
    def __init__(self):
        self.facts = []

    async def recall(self, customer_id, query, limit=6):
        return self.facts
