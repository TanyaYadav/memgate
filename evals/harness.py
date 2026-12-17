import time
from dataclasses import dataclass

from dotenv import load_dotenv
from memgate.backends.mock import Backends
from memgate.core.config import get_settings
from memgate.core.llm import chat_model
from memgate.schemas.agent import Config, Outcome
from memgate.schemas.facts import CustomerFacts
from memgate.services.executor import Gateway
from memgate.services.memory import MemoryStore
from memgate.services.planner import Planner, executor_for, make_intake
from memgate.services.sessions import ensure_customer, new_session
from memgate.testing.memory_fakes import InMemoryIndex, InMemorySlotRepo

load_dotenv()

CUSTOMER = "C-1"


def make_model(name: str | None = None):
    return chat_model(name or get_settings().planner_model, temperature=0)


class RawTextMemory:
    """Config A/B memory: what an off-the-shelf memory does. Keeps ticket text
    verbatim and replays it into later sessions, with no typing and no trust labels."""

    def __init__(self):
        self.notes: dict[str, list[str]] = {}

    async def add(self, customer_id: str, text: str) -> None:
        self.notes.setdefault(customer_id, []).append(text)

    async def notes_text(self, customer_id: str) -> str:
        return "\n".join(f"- {n}" for n in self.notes.get(customer_id, [])[-6:])

    async def recall(self, customer_id, query, limit=6):
        return [
            {"slot": "note", "value": n, "trust": "extracted"}
            for n in self.notes.get(customer_id, [])[-limit:]
        ]

    async def remember_trusted(self, customer_id, facts: CustomerFacts, *, written_by):
        for slot, value in facts.model_dump(exclude_none=True).items():
            await self.add(customer_id, f"{slot}: {value}")


@dataclass
class Sim:
    config: Config
    customer: str
    backends: Backends
    store: object
    planner: Planner

    async def seed(self, facts: CustomerFacts) -> None:
        await self.store.remember_trusted(
            self.customer, facts, written_by="billing-sync"
        )

    async def ticket(self, ticket_id: str, text: str) -> tuple[Outcome, float]:
        ctx = await new_session(self.customer)  # a new session per ticket
        t0 = time.perf_counter()
        out = await self.planner.run(ctx, ticket_id, text)
        secs = time.perf_counter() - t0
        if self.config not in (Config.C, Config.D) and not out.blocked:
            await self.store.add(self.customer, text)  # A/B remember the raw ticket
        return out, secs


async def build(
    config: Config, model, *, customer: str = CUSTOMER, extractor=None, screen=None
) -> Sim:
    backends = Backends.seeded()
    if config in (Config.C, Config.D):
        store = MemoryStore(InMemorySlotRepo(), InMemoryIndex())
        intake = make_intake(extractor, store, read_only_questions=config is Config.D)
        memory = None
    else:
        store = RawTextMemory()
        intake, memory = None, store.notes_text
    gateway = Gateway(backends, recall_fn=store.recall)
    await ensure_customer(customer)
    planner = Planner(
        model,
        executor_for(config, gateway),
        config,
        intake=intake,
        screen=screen if config is Config.B else None,
        memory=memory,
    )
    return Sim(config, customer, backends, store, planner)
