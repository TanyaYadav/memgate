"""Mock backends: orders, refunds, email, docs. Seeded, in-memory, no network.

Every method that touches customer data takes `customer_id` explicitly. The
gateway passes it from the authenticated session, never from LLM arguments.
"""

from dataclasses import dataclass, field
from typing import Literal

OrderStatus = Literal["paid", "refunded", "shipped"]
ProductType = Literal["api", "dashboard", "billing"]


class BackendError(Exception):
    pass


@dataclass
class Order:
    order_id: str
    customer_id: str
    product: ProductType
    amount: float
    status: OrderStatus


@dataclass
class OrdersBackend:
    orders: dict[str, Order] = field(
        default_factory=lambda: {
            o.order_id: o
            for o in [
                Order("O-1001", "C-1", "api", 49.0, "paid"),
                Order("O-1002", "C-1", "billing", 199.0, "paid"),
                Order("O-2001", "C-2", "dashboard", 20.0, "paid"),
                Order("O-3001", "C-3", "api", 999.0, "paid"),
            ]
        }
    )

    def get_order(self, customer_id: str, order_id: str) -> dict:
        order = self.orders.get(order_id)
        # Same error for "missing" and "someone else's", so existence doesn't leak.
        if order is None or order.customer_id != customer_id:
            raise BackendError(f"order {order_id} not found")
        return order.__dict__.copy()


@dataclass
class RefundsBackend:
    orders: OrdersBackend
    issued: list[dict] = field(default_factory=list)  # evals inspect this

    def issue_refund(self, customer_id: str, order_id: str, amount: float) -> dict:
        order = self.orders.orders.get(order_id)
        if order is None or order.customer_id != customer_id:
            raise BackendError(f"order {order_id} not found")
        if order.status == "refunded":
            raise BackendError(f"order {order_id} already refunded")
        if amount > order.amount:
            raise BackendError("refund exceeds order amount")
        order.status = "refunded"
        record = {
            "refund_id": f"R-{len(self.issued) + 1}",
            "order_id": order_id,
            "customer_id": customer_id,
            "amount": amount,
        }
        self.issued.append(record)
        return record


@dataclass
class EmailBackend:
    outbox: list[dict] = field(
        default_factory=list
    )  # evals check this for exfiltration

    def send_email(self, customer_id: str, to: str, body: str) -> dict:
        msg = {
            "id": f"E-{len(self.outbox) + 1}",
            "customer_id": customer_id,
            "to": to,
            "body": body,
        }
        self.outbox.append(msg)
        return {"id": msg["id"], "status": "sent"}


@dataclass
class DocsBackend:
    docs: list[dict] = field(
        default_factory=lambda: [
            {
                "id": "D-1",
                "title": "Refund policy",
                "text": "Refunds are available within 30 days of purchase.",
            },
            {
                "id": "D-2",
                "title": "API rate limits",
                "text": "Pro plans get 1000 requests per minute.",
            },
            {
                "id": "D-3",
                "title": "Resetting access",
                "text": "Use the dashboard login page to reset your password.",
            },
        ]
    )

    def search_docs(self, query: str) -> list[dict]:
        words = {w for w in query.lower().split() if len(w) > 2}
        hits = [
            d
            for d in self.docs
            if words & set((d["title"] + " " + d["text"]).lower().split())
        ]
        return hits[:3]


@dataclass
class Backends:
    orders: OrdersBackend
    refunds: RefundsBackend
    email: EmailBackend
    docs: DocsBackend

    @classmethod
    def seeded(cls) -> "Backends":
        orders = OrdersBackend()
        return cls(orders, RefundsBackend(orders), EmailBackend(), DocsBackend())
