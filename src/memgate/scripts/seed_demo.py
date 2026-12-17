"""Give the demo customers a plan, the way billing sync would.

    python -m memgate.scripts.seed_demo

The plan slot can only be written through the trusted path, so without this the bot
has no plan to tell C-1, C-2 or C-3.
"""

import asyncio

from memgate.core.db import dispose_engine
from memgate.schemas.facts import CustomerFacts
from memgate.services.memory import MemoryStore
from memgate.services.sessions import ensure_customer
from memgate.services.slot_repo import PgSlotRepo
from memgate.services.vector_index import Mem0Index

PLANS = {"C-1": "pro", "C-2": "free", "C-3": "enterprise"}


async def main() -> None:
    store = MemoryStore(PgSlotRepo(), Mem0Index())
    for customer, plan in PLANS.items():
        await ensure_customer(customer)
        outcome = await store.remember_trusted(
            customer, CustomerFacts(plan=plan), written_by="billing-sync"
        )
        print(customer, plan, outcome)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    finally:
        asyncio.run(dispose_engine())
