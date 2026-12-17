import uuid
from datetime import datetime, timezone

from memgate.schemas.memory import SlotRow


class InMemoryIndex:
    def __init__(self):
        self.items: dict[str, tuple[str, str]] = {}  # id -> (customer_id, text)
        self._n = 0

    def add(self, customer_id, text, metadata):
        self._n += 1
        i = f"m{self._n}"
        self.items[i] = (customer_id, text)
        return i

    @staticmethod
    def _tokens(s: str) -> set[str]:
        return set(s.lower().replace(":", " ").split())

    def _ranked(self, query, candidates):
        q = self._tokens(query)
        scored = [(len(q & self._tokens(t)), i) for i, (_c, t) in candidates]
        return [i for s, i in sorted(scored, key=lambda x: -x[0]) if s > 0]

    def search(self, customer_id, query, limit):
        cands = [(i, v) for i, v in self.items.items() if v[0] == customer_id]
        return self._ranked(query, cands)[:limit]

    def delete(self, index_id):
        self.items.pop(index_id, None)


class LeakyIndex(InMemoryIndex):
    """A deliberately broken index that ignores the customer filter."""

    def search(self, customer_id, query, limit):
        return self._ranked(query, list(self.items.items()))[:limit]


class InMemorySlotRepo:
    def __init__(self):
        self.rows: list[dict] = []

    @staticmethod
    def _view(r) -> SlotRow:
        return SlotRow(
            r["id"],
            r["slot"],
            r["value"],
            r["trust"],
            r["confirmations"],
            r["last_confirmed"],
            r["source_ticket_id"],
            r["mem0_id"],
        )

    def _active(self, customer_id):
        return [
            r
            for r in self.rows
            if r["customer_id"] == customer_id and r["status"] == "active"
        ]

    async def get_active(self, customer_id, slot):
        for r in self._active(customer_id):
            if r["slot"] == slot:
                return self._view(r)
        return None

    async def list_active(self, customer_id):
        return [
            self._view(r)
            for r in sorted(self._active(customer_id), key=lambda r: r["slot"])
        ]

    async def confirm(self, customer_id, row_id):
        for r in self.rows:
            if r["id"] == row_id and r["customer_id"] == customer_id:
                r["confirmations"] += 1
                r["last_confirmed"] = datetime.now(timezone.utc)

    def _insert(self, customer_id, slot, value, trust, ticket_id, mem0_id, status):
        now = datetime.now(timezone.utc)
        self.rows.append(
            {
                "id": uuid.uuid4().hex,
                "customer_id": customer_id,
                "slot": slot,
                "value": value,
                "trust": trust,
                "status": status,
                "confirmations": 1,
                "last_confirmed": now,
                "source_ticket_id": ticket_id,
                "mem0_id": mem0_id,
            }
        )

    async def write_active(
        self, customer_id, slot, value, trust, ticket_id, mem0_id, supersede_id=None
    ):
        old = None
        if supersede_id:
            for r in self.rows:
                if r["id"] == supersede_id and r["customer_id"] == customer_id:
                    r["status"] = "superseded"
                    old = r["mem0_id"]
        if any(r["slot"] == slot for r in self._active(customer_id)):
            raise RuntimeError("invariant violated: two active rows for one slot")
        self._insert(customer_id, slot, value, trust, ticket_id, mem0_id, "active")
        return old

    async def write_quarantined(self, customer_id, slot, value, trust, ticket_id):
        self._insert(customer_id, slot, value, trust, ticket_id, None, "quarantined")
