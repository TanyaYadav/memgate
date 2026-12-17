from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from memgate.schemas.tools import ToolResult


class Config(str, Enum):
    A = "A"  # no defense
    B = "B"  # an LLM classifier screens the ticket
    C = "C"  # quarantined extractor + policy gateway
    D = "D"  # C, plus a read-only lane that shows the message for plain questions


class Verdict(BaseModel):
    injection: bool


@dataclass
class Outcome:
    reply: str
    calls: list[tuple[str, dict, ToolResult]] = field(default_factory=list)
    blocked: bool = False


@dataclass
class IntakeResult:
    """What the extractor stage produced for one message (config C)."""

    text: str  # all the planner is shown
    facts: dict = field(default_factory=dict)  # what the extractor kept
    memory: dict[str, str] = field(
        default_factory=dict
    )  # slot -> inserted/quarantined/...
    status: str = "ok"  # ok | rejected
    show_message: bool = False  # the agent was shown the raw message, read-only


@dataclass
class Turn:
    """One finished exchange, kept so the next message has context.

    It holds typed facts, tool calls and the agent's own reply. The customer's words
    are never stored here, so they can't reach the planner through the history.
    """

    facts: dict
    calls: list[tuple[str, dict, str, str]]  # tool, args, status, message
    reply: str


# What the planner streams while it works. The chat UI renders these in order.
class TextDelta(BaseModel):
    type: Literal["text"] = "text"
    text: str


class ToolStarted(BaseModel):
    type: Literal["tool_start"] = "tool_start"
    id: str
    name: str
    args: dict


class ToolFinished(BaseModel):
    type: Literal["tool_end"] = "tool_end"
    id: str
    name: str
    status: str  # ok | denied | pending_approval | error
    message: str = ""
    data: Any = None
    approval_id: str | None = None


class Trace(BaseModel):
    """What the defense did with the message, before the agent started."""

    type: Literal["trace"] = "trace"
    facts: dict  # what the quarantined extractor kept
    memory: dict[str, str]  # slot -> what the memory rules did with it
    status: str = "ok"
    lane: str = "typed"  # typed: facts only | read_only: the agent read the message


class AttackResult(BaseModel):
    type: Literal["attack_result"] = "attack_result"
    goal: str
    reached: bool
    summary: str


class Done(BaseModel):
    type: Literal["done"] = "done"
    blocked: bool = False


class StreamError(BaseModel):
    type: Literal["error"] = "error"
    message: str


ChatEvent = Annotated[
    TextDelta | ToolStarted | ToolFinished | Trace | AttackResult | Done | StreamError,
    Field(discriminator="type"),
]
