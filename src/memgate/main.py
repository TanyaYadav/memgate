from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from memgate.api.routes import approvals, chat, demo, health, tickets, web
from memgate.backends.mock import Backends
from memgate.core.config import get_settings
from memgate.core.db import dispose_engine
from memgate.core.llm import chat_model
from memgate.prompts.planner import CHAT_SYSTEM_PROMPT
from memgate.schemas.agent import Config
from memgate.services.conversations import ConversationStore
from memgate.services.executor import Gateway
from memgate.services.extractor import Extractor
from memgate.services.memory import MemoryStore
from memgate.services.planner import Planner, make_intake
from memgate.services.slot_repo import PgSlotRepo
from memgate.services.vector_index import Mem0Index


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = MemoryStore(PgSlotRepo(), Mem0Index())
    gateway = Gateway(Backends.seeded(), recall_fn=store.recall)
    model = chat_model(get_settings().planner_model, temperature=0)
    intake = make_intake(Extractor.from_settings(), store, read_only_questions=True)
    app.state.gateway = gateway
    app.state.store = store
    app.state.intake = intake
    app.state.conversations = ConversationStore()
    app.state.planner = Planner(
        model,
        gateway.execute,
        Config.D,
        intake=intake,
        system_prompt=CHAT_SYSTEM_PROMPT,
    )
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    app = FastAPI(title="MemGate", lifespan=lifespan)
    app.include_router(web.router)
    app.include_router(health.router)
    app.include_router(chat.router)
    app.include_router(demo.router)
    app.include_router(tickets.router)
    app.include_router(approvals.router)
    app.mount("/assets", StaticFiles(directory=web.WEB_DIR / "assets"), name="assets")
    return app


app = create_app()
