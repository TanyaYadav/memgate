from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from memgate.api.deps import GatewayDep, require_api_key
from memgate.schemas.api import ApprovalDecision
from memgate.schemas.tools import ToolResult

router = APIRouter(
    prefix="/approvals", tags=["approvals"], dependencies=[Depends(require_api_key)]
)


@router.get("")
async def list_pending(
    gateway: GatewayDep, customer_id: str | None = None
) -> list[dict]:
    """Actions waiting for an operator. All customers if customer_id is omitted."""
    return await gateway.list_pending(customer_id)


@router.get("/{approval_id}")
async def explain(approval_id: UUID, customer_id: str, gateway: GatewayDep) -> dict:
    result = await gateway.explain(str(approval_id), customer_id)
    if result is None:
        raise HTTPException(404, "approval not found for this customer")
    return result


@router.post("/{approval_id}/approve")
async def approve(
    approval_id: UUID, body: ApprovalDecision, gateway: GatewayDep
) -> ToolResult:
    return await gateway.approve(str(approval_id), body.customer_id, body.operator)


@router.post("/{approval_id}/reject")
async def reject(
    approval_id: UUID, body: ApprovalDecision, gateway: GatewayDep
) -> ToolResult:
    return await gateway.reject(str(approval_id), body.customer_id, body.operator)
