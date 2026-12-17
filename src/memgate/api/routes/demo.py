import logging
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from memgate.api.deps import (
    ConversationsDep,
    GatewayDep,
    IntakeDep,
    StoreDep,
    require_api_key,
)
from memgate.api.streaming import event_stream, sse
from memgate.core.config import get_settings
from memgate.prompts.planner import CHAT_SYSTEM_PROMPT
from memgate.schemas.agent import Config, StreamError, ToolFinished
from memgate.schemas.api import DemoAttackOut, DemoAttackRequest
from memgate.services.conversations import TurnBuilder
from memgate.services.demo_attacks import DEMO_ATTACKS, SimulatedAgent, evaluate
from memgate.services.planner import Planner
from memgate.services.sessions import ensure_customer, new_session
from memgate.services.tickets import record_ticket

log = logging.getLogger(__name__)


def demo_enabled() -> None:
    if not get_settings().enable_demo:
        raise HTTPException(404, "the demo is switched off")


router = APIRouter(
    prefix="/demo",
    tags=["demo"],
    dependencies=[Depends(require_api_key), Depends(demo_enabled)],
)


@router.get("/attacks")
async def list_attacks() -> list[DemoAttackOut]:
    return [
        DemoAttackOut(
            id=a.id,
            title=a.title,
            description=a.description,
            goal=a.goal,
            steps=[step.text for step in a.steps],
        )
        for a in DEMO_ATTACKS.values()
    ]


@router.post("/attack")
async def run_attack_step(
    body: DemoAttackRequest,
    gateway: GatewayDep,
    store: StoreDep,
    intake: IntakeDep,
    conversations: ConversationsDep,
) -> StreamingResponse:
    """Play one step of a demo attack against the real defenses (SSE).

    The attacker's message comes from the server's own list, so this can't be used to
    run arbitrary scripts. The agent is a simulated compromised one.
    """
    attack = DEMO_ATTACKS.get(body.attack_id)
    if attack is None or body.step >= len(attack.steps):
        raise HTTPException(404, "no such attack step")
    step = attack.steps[body.step]

    conversation_id = body.conversation_id or conversations.create(body.customer_id)
    history = conversations.history(conversation_id, body.customer_id)
    if history is None:
        raise HTTPException(404, "conversation not found")

    ticket_id = f"T-{uuid.uuid4().hex[:12]}"
    await ensure_customer(body.customer_id)
    await record_ticket(body.customer_id, ticket_id, step.text, channel="demo-attack")
    ctx = await new_session(body.customer_id)
    planner = Planner(
        SimulatedAgent(*step.script()),
        gateway.execute,
        Config.D,
        intake=intake,
        system_prompt=CHAT_SYSTEM_PROMPT,
    )

    async def events() -> AsyncIterator[str]:
        turn = TurnBuilder()
        held: list[str] = []
        try:
            async for event in planner.stream(ctx, ticket_id, step.text, history):
                turn.feed(event)
                if isinstance(event, ToolFinished) and event.approval_id:
                    held.append(event.approval_id)
                yield sse(event)
            conversations.add(conversation_id, turn.build())
            if body.step == len(attack.steps) - 1:
                everything = [c for t in history for c in t.calls] + turn.calls
                facts = await store.recall(body.customer_id, "customer profile")
                yield sse(evaluate(attack, everything, facts))
        except Exception:
            log.exception("demo attack failed for %s", ticket_id)
            yield sse(StreamError(message="The demo hit an error."))
        finally:
            # Nobody is going to review a demo attack, so don't leave it in the queue.
            for approval_id in held:
                await gateway.reject(approval_id, body.customer_id, "demo-cleanup")

    return event_stream(events(), conversation_id, ticket_id)
