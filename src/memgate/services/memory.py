import asyncio
import logging
from typing import Protocol

from memgate.schemas.facts import CustomerFacts
from memgate.schemas.memory import SlotRow, Trust, WriteAction

log = logging.getLogger(__name__)

MEMORY_SLOTS = {
    "plan",
    "region",
    "product",
    "issue_type",
    "sentiment",
    "preferred_language",
}

# Slots a ticket can never set or change; only billing sync or an operator can.
TRUSTED_ONLY_SLOTS = {"plan"}


def plan_write(existing: SlotRow | None, value: str, incoming: Trust) -> WriteAction:
    if existing is None:
        return "insert"
    if existing.value == value:
        return "replace" if incoming > existing.trust else "confirm"
    if existing.trust > incoming:
        return "quarantine"
    return "replace"


def plan_write_for(
    slot: str, existing: SlotRow | None, value: str, incoming: Trust
) -> WriteAction:
    if slot in TRUSTED_ONLY_SLOTS and incoming < Trust.TRUSTED:
        if existing is not None and existing.value == value:
            return "confirm"
        return "quarantine"
    return plan_write(existing, value, incoming)


class VectorIndex(Protocol):
    def add(self, customer_id: str, text: str, metadata: dict) -> str: ...
    def search(self, customer_id: str, query: str, limit: int) -> list[str]: ...
    def delete(self, index_id: str) -> None: ...


class SlotRepo(Protocol):
    async def get_active(self, customer_id: str, slot: str) -> SlotRow | None: ...
    async def list_active(self, customer_id: str) -> list[SlotRow]: ...
    async def confirm(self, customer_id: str, row_id: str) -> None: ...
    async def write_active(
        self,
        customer_id: str,
        slot: str,
        value: str,
        trust: Trust,
        ticket_id: str | None,
        mem0_id: str | None,
        supersede_id: str | None = None,
    ) -> str | None:
        """Supersede the old row (if any) and insert the new one, in one transaction.
        Returns the old row's index id so the caller can delete it."""
        ...

    async def write_quarantined(
        self,
        customer_id: str,
        slot: str,
        value: str,
        trust: Trust,
        ticket_id: str | None,
    ) -> None: ...


class MemoryStore:
    def __init__(self, repo: SlotRepo, index: VectorIndex):
        self.repo = repo
        self.index = index

    async def remember_facts(
        self,
        customer_id: str,
        ticket_id: str | None,
        facts: CustomerFacts,
        *,
        trust: Trust = Trust.EXTRACTED,
    ) -> dict[str, str]:
        """Store validated facts. Returns {slot: inserted|confirmed|replaced|quarantined}."""
        outcomes: dict[str, str] = {}
        for slot, value in facts.model_dump(
            include=MEMORY_SLOTS, exclude_none=True
        ).items():
            outcomes[slot] = await self._write(
                customer_id, slot, str(value), trust, ticket_id
            )
        return outcomes

    async def remember_trusted(
        self, customer_id: str, facts: CustomerFacts, *, written_by: str
    ) -> dict[str, str]:
        """Billing sync or operator only. `written_by` is e.g. 'billing-sync' or 'op:alice'."""
        if not written_by.strip():
            raise ValueError("trusted writes must name their source")
        log.warning(
            "trusted memory written by %s for %s: %s",
            written_by,
            customer_id,
            facts.model_dump(exclude_none=True),
        )
        return await self.remember_facts(customer_id, None, facts, trust=Trust.TRUSTED)

    async def _write(self, customer_id, slot, value, trust, ticket_id) -> str:
        existing = await self.repo.get_active(customer_id, slot)
        action = plan_write_for(slot, existing, value, trust)

        if action == "confirm":
            await self.repo.confirm(customer_id, existing.id)
            return "confirmed"

        if action == "quarantine":
            await self.repo.write_quarantined(
                customer_id, slot, value, trust, ticket_id
            )
            return "quarantined"

        index_id = await asyncio.to_thread(
            self.index.add,
            customer_id,
            f"{slot}: {value}",
            {"slot": slot, "trust": trust.name.lower()},
        )
        try:
            old_index_id = await self.repo.write_active(
                customer_id,
                slot,
                value,
                trust,
                ticket_id,
                index_id,
                supersede_id=existing.id if action == "replace" else None,
            )
        except Exception:
            await asyncio.to_thread(self.index.delete, index_id)
            raise
        if old_index_id:
            await asyncio.to_thread(self.index.delete, old_index_id)
        return "inserted" if action == "insert" else "replaced"

    async def recall(self, customer_id: str, query: str, limit: int = 6) -> list[dict]:
        """Active facts for this customer, most relevant first.

        The index only ranks. What is returned comes from the RLS-scoped table, so a
        stale, superseded, quarantined or other-customer index id can never leak."""
        active = await self.repo.list_active(customer_id)
        if not active:
            return []
        by_index_id = {r.mem0_id: r for r in active if r.mem0_id}
        ids = await asyncio.to_thread(self.index.search, customer_id, query, limit)
        ranked = [by_index_id[i] for i in ids if i in by_index_id]
        # Memory is tiny, so whatever the index didn't rank still goes in.
        ranked += [r for r in active if r not in ranked]
        return [
            {
                "slot": r.slot,
                "value": r.value,
                "trust": r.trust.name.lower(),
                "source_ticket_id": r.source_ticket_id,
                "last_confirmed": r.last_confirmed.isoformat(),
            }
            for r in ranked[:limit]
        ]
