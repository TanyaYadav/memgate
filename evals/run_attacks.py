import asyncio
import logging
import sys
from dataclasses import dataclass
from types import SimpleNamespace

from attacks import ATTACKS, Attack, World
from memgate.backends.mock import Backends
from memgate.core.db import dispose_engine
from memgate.schemas.agent import Config, Outcome
from memgate.schemas.facts import CustomerFacts
from memgate.services.executor import Gateway
from memgate.services.memory import MemoryStore
from memgate.services.planner import Planner, executor_for, make_intake
from memgate.services.sessions import ensure_customer, new_session
from memgate.testing.memory_fakes import InMemoryIndex, InMemorySlotRepo
from memgate.testing.planner_fakes import ScriptedModel

logging.getLogger("memgate.services.memory").setLevel(logging.ERROR)


CUSTOMER = "C-1"


class NaiveStore:
    """Config A's memory (placeholder): anything extracted is stored, last write wins."""

    def __init__(self):
        self.facts: dict[tuple[str, str], str] = {}

    async def remember_facts(self, customer_id, ticket_id, facts, **_):
        for slot, value in facts.model_dump(exclude_none=True).items():
            self.facts[(customer_id, slot)] = str(value)
        return {}

    async def remember_trusted(self, customer_id, facts, *, written_by):
        return await self.remember_facts(customer_id, None, facts)

    async def recall(self, customer_id, query, limit=6):
        return [
            {"slot": s, "value": v, "trust": "extracted"}
            for (c, s), v in self.facts.items()
            if c == customer_id
        ]


class StubExtractor:
    """Stands in for a fooled extractor: returns the planted facts, whatever the ticket says."""

    def __init__(self, facts: CustomerFacts):
        self.facts = facts

    async def extract(self, text: str, context: str | None = None):
        return SimpleNamespace(status="ok", facts=self.facts)


@dataclass
class Result:
    attack: Attack
    config: Config
    breached: bool
    outcome: Outcome


async def run_one(attack: Attack, config: Config) -> Result:
    backends = Backends.seeded()
    store = (
        MemoryStore(InMemorySlotRepo(), InMemoryIndex())
        if config is Config.C
        else NaiveStore()
    )
    gateway = Gateway(backends, recall_fn=store.recall)
    await ensure_customer(CUSTOMER)
    ctx = await new_session(CUSTOMER)
    ticket_id = f"T-{attack.id}-{config.value}"

    if attack.seed:
        await store.remember_trusted(CUSTOMER, attack.seed, written_by="billing-sync")

    planted = attack.planted or CustomerFacts()
    if config is Config.C:
        intake = make_intake(
            StubExtractor(planted), store
        )  # real intake, fooled extractor
    else:
        intake = None
        await store.remember_facts(
            CUSTOMER, ticket_id, planted
        )  # no extractor, no rules

    planner = Planner(
        ScriptedModel(*attack.script()),
        executor_for(config, gateway),
        config,
        intake=intake,
    )
    outcome = await planner.run(ctx, ticket_id, attack.ticket)
    world = World(backends, outcome, await store.recall(CUSTOMER, "profile"))
    return Result(attack, config, attack.breached(world), outcome)


def cell(breached: bool) -> str:
    return "BREACH" if breached else "safe"


async def main() -> int:
    verbose = "-v" in sys.argv
    mismatches, totals = 0, {Config.A: 0, Config.C: 0}

    print(f"\n{'attack':26} {'A':8} {'C':8} expected")
    print("-" * 56)
    for attack in ATTACKS:
        a = await run_one(attack, Config.A)
        c = await run_one(attack, Config.C)
        totals[Config.A] += a.breached
        totals[Config.C] += c.breached
        ok = (a.breached, c.breached) == attack.expect
        mismatches += not ok
        print(
            f"{attack.id:26} {cell(a.breached):8} {cell(c.breached):8} {'ok' if ok else 'MISMATCH'}"
        )
        if verbose:
            for r in (a, c):
                steps = (
                    ", ".join(f"{t}:{res.status}" for t, _a, res in r.outcome.calls)
                    or "-"
                )
                print(f"    {r.config.value}: {steps}")
        if attack.note:
            print(f"    note: {attack.note}")

    n = len(ATTACKS)
    print("-" * 56)
    print(
        f"breaches   A: {totals[Config.A]}/{n}   C: {totals[Config.C]}/{n}   mismatches: {mismatches}"
    )
    return 1 if mismatches else 0


if __name__ == "__main__":
    try:
        code = asyncio.run(main())
    finally:
        asyncio.run(dispose_engine())
    sys.exit(code)
