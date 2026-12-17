from collections.abc import AsyncIterator

from fastapi.responses import StreamingResponse

from memgate.schemas.agent import ChatEvent


def sse(event: ChatEvent) -> str:
    return f"data: {event.model_dump_json()}\n\n"


def event_stream(
    events: AsyncIterator[str], conversation_id: str, ticket_id: str
) -> StreamingResponse:
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # don't let a proxy buffer the stream
            "X-Conversation-Id": conversation_id,
            "X-Ticket-Id": ticket_id,
        },
    )
