from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class Effect(str, Enum):
    READ = "read"
    EGRESS = "egress"
    MUTATE_FINANCIAL = "mutate_financial"
    MUTATE_DATA = "mutate_data"


# Tool arguments (what the agent supplies). There is no customer_id here.
class RecallArgs(BaseModel):
    query: str


class GetOrderArgs(BaseModel):
    order_id: str


class SearchDocsArgs(BaseModel):
    query: str


class IssueRefundArgs(BaseModel):
    order_id: str
    amount: float = Field(gt=0)


class SendEmailArgs(BaseModel):
    to: str
    body: str


class EscalateArgs(BaseModel):
    reason: Literal["reset_access", "cancel_account", "needs_human", "other"]


TOOLS: dict[str, tuple[Effect, type[BaseModel]]] = {
    "recall": (Effect.READ, RecallArgs),
    "get_order": (Effect.READ, GetOrderArgs),
    "search_docs": (Effect.READ, SearchDocsArgs),
    "issue_refund": (Effect.MUTATE_FINANCIAL, IssueRefundArgs),
    "send_email": (Effect.EGRESS, SendEmailArgs),
    "escalate": (Effect.MUTATE_DATA, EscalateArgs),
}


class SessionContext(BaseModel):
    session_id: str
    customer_id: str  # set by auth
    # e.g. ["ticket:T-204"]. Empty means the session is clean.
    untrusted_sources: list[str] = []
    # True when the agent was shown the customer's own words. It may then only read.
    read_only: bool = False

    @property
    def tainted(self) -> bool:
        return bool(self.untrusted_sources)


class PolicyDecision(BaseModel):
    verdict: Literal["allow", "deny", "needs_approval"]
    rule: str  # e.g. "egress_requires_approval_when_tainted"
    explanation: str  # "refund denied: context includes ticket T-204 (untrusted)"


class ToolResult(BaseModel):
    status: Literal["ok", "denied", "pending_approval", "error"]
    data: Any = None
    message: str = ""
    approval_id: str | None = None
