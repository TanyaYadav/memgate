from pydantic import BaseModel, Field


class TicketRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    ticket_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=10_000)


class ChatRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=10_000)
    conversation_id: str | None = Field(
        default=None, max_length=64
    )  # omit to start one


class DemoAttackRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    attack_id: str = Field(min_length=1, max_length=64)
    step: int = Field(default=0, ge=0, le=10)
    conversation_id: str | None = Field(default=None, max_length=64)


class DemoAttackOut(BaseModel):
    id: str
    title: str
    description: str
    goal: str
    steps: list[str]  # what the attacker types, in order


class ToolCallOut(BaseModel):
    tool: str
    status: str
    message: str = ""
    approval_id: str | None = None  # set when the call is waiting for an operator


class TicketResponse(BaseModel):
    reply: str
    blocked: bool
    tool_calls: list[ToolCallOut]


class ApprovalDecision(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    operator: str = Field(min_length=1, max_length=128)
