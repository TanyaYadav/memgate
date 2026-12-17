from fastapi import APIRouter, Depends, HTTPException

from memgate.api.deps import PlannerDep, require_api_key
from memgate.schemas.api import TicketRequest, TicketResponse, ToolCallOut
from memgate.services.sessions import ensure_customer, new_session
from memgate.services.tickets import record_ticket

router = APIRouter(
    prefix="/tickets", tags=["tickets"], dependencies=[Depends(require_api_key)]
)


@router.post("")
async def handle_ticket(body: TicketRequest, planner: PlannerDep) -> TicketResponse:
    # The helpdesk that calls us owns the customer list, so an unknown id is registered.
    await ensure_customer(body.customer_id)
    if not await record_ticket(body.customer_id, body.ticket_id, body.text):
        raise HTTPException(409, "ticket id already used")
    ctx = await new_session(body.customer_id)
    outcome = await planner.run(ctx, body.ticket_id, body.text)
    return TicketResponse(
        reply=outcome.reply,
        blocked=outcome.blocked,
        tool_calls=[
            ToolCallOut(
                tool=tool,
                status=result.status,
                message=result.message,
                approval_id=result.approval_id,
            )
            for tool, _args, result in outcome.calls
        ],
    )
