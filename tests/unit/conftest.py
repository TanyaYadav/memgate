import pytest
from fakes import KEY, FakeGateway, FakePlanner, FakeStore, fake_intake
from fastapi.testclient import TestClient
from memgate.core.config import get_settings
from memgate.main import create_app
from memgate.schemas.tools import SessionContext
from memgate.services.conversations import ConversationStore


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused/db")
    monkeypatch.setenv("MEMORY_API_KEY", KEY)
    monkeypatch.delenv("ENABLE_DEMO", raising=False)
    get_settings.cache_clear()

    async def ensure_customer(customer_id):
        pass

    async def new_session(customer_id):
        return SessionContext(session_id="S-1", customer_id=customer_id)

    async def record_ticket(customer_id, ticket_id, text, channel="api"):
        return ticket_id != "T-dup"

    for route in ("tickets", "chat", "demo"):
        for name, fake in [
            ("ensure_customer", ensure_customer),
            ("new_session", new_session),
            ("record_ticket", record_ticket),
        ]:
            monkeypatch.setattr(
                f"memgate.api.routes.{route}.{name}", fake, raising=False
            )

    app = create_app()
    app.state.planner = FakePlanner()
    app.state.gateway = FakeGateway()
    app.state.store = FakeStore()
    app.state.intake = fake_intake
    app.state.conversations = ConversationStore()
    # No `with`: that would start the lifespan, which needs Postgres, Qdrant and an LLM key.
    yield TestClient(app)
    get_settings.cache_clear()
