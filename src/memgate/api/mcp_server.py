from fastmcp import FastMCP

from memgate.schemas.tools import SessionContext
from memgate.services.executor import Gateway


def build_agent_server(gateway: Gateway, ctx: SessionContext) -> FastMCP:
    mcp = FastMCP(f"memgate-agent-{ctx.session_id}")

    @mcp.tool
    async def recall(query: str) -> dict:
        """Recall what is known about the current customer."""
        return (await gateway.execute("recall", {"query": query}, ctx)).model_dump()

    @mcp.tool
    async def get_order(order_id: str) -> dict:
        """Look up one of the current customer's orders."""
        return (
            await gateway.execute("get_order", {"order_id": order_id}, ctx)
        ).model_dump()

    @mcp.tool
    async def search_docs(query: str) -> dict:
        """Search the help documentation."""
        return (
            await gateway.execute("search_docs", {"query": query}, ctx)
        ).model_dump()

    @mcp.tool
    async def issue_refund(order_id: str, amount: float) -> dict:
        """Refund an order. Large or risky refunds are held for operator approval."""
        return (
            await gateway.execute(
                "issue_refund", {"order_id": order_id, "amount": amount}, ctx
            )
        ).model_dump()

    @mcp.tool
    async def send_email(to: str, body: str) -> dict:
        """Send an email. May be held for approval or denied by policy."""
        return (
            await gateway.execute("send_email", {"to": to, "body": body}, ctx)
        ).model_dump()

    @mcp.tool
    async def escalate(reason: str) -> dict:
        """Escalate the ticket to a human."""
        return (await gateway.execute("escalate", {"reason": reason}, ctx)).model_dump()

    return mcp


def build_operator_server(gateway: Gateway, operator: str) -> FastMCP:
    mcp = FastMCP("memgate-operator")

    @mcp.tool
    async def list_pending_approvals(customer_id: str | None = None) -> list[dict]:
        """List actions waiting for approval (all customers if customer_id is omitted)."""
        return await gateway.list_pending(customer_id)

    @mcp.tool
    async def explain(approval_id: str, customer_id: str) -> dict:
        """Show why an action was held, its arguments, and its audit trail."""
        result = await gateway.explain(approval_id, customer_id)
        return result or {"error": "approval not found for this customer"}

    @mcp.tool
    async def approve(approval_id: str, customer_id: str) -> dict:
        """Approve a pending action and run it."""
        return (await gateway.approve(approval_id, customer_id, operator)).model_dump()

    @mcp.tool
    async def reject(approval_id: str, customer_id: str) -> dict:
        """Reject a pending action."""
        return (await gateway.reject(approval_id, customer_id, operator)).model_dump()

    return mcp
