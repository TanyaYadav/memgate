import logging
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from memgate.api.deps import ConversationsDep, PlannerDep, require_api_key
from memgate.api.streaming import event_stream, sse
from memgate.schemas.agent import StreamError
from memgate.schemas.api import ChatRequest
from memgate.services.conversations import TurnBuilder
from memgate.services.sessions import ensure_customer, new_session
from memgate.services.tickets import record_ticket

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/chat", tags=["chat"], dependencies=[Depends(require_api_key)]
)


@router.post("")
async def chat(
    body: ChatRequest, planner: PlannerDep, conversations: ConversationsDep
) -> StreamingResponse:
    """Handle one message of a conversation and stream what the agent does (SSE)."""
    conversation_id = body.conversation_id or conversations.create(body.customer_id)
    history = conversations.history(conversation_id, body.customer_id)
    if history is None:
        raise HTTPException(404, "conversation not found")

    ticket_id = f"T-{uuid.uuid4().hex[:12]}"
    await ensure_customer(body.customer_id)
    await record_ticket(body.customer_id, ticket_id, body.text, channel="chat")
    ctx = await new_session(body.customer_id)

    async def events() -> AsyncIterator[str]:
        turn = TurnBuilder()
        try:
            async for event in planner.stream(ctx, ticket_id, body.text, history):
                turn.feed(event)
                yield sse(event)
            conversations.add(conversation_id, turn.build())
        except Exception:
            # The response has already started, so the status code can't change.
            log.exception("chat stream failed for %s", ticket_id)
            yield sse(StreamError(message="Something went wrong. Please try again."))

    return event_stream(events(), conversation_id, ticket_id)
