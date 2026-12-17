import hmac
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from memgate.core.config import get_settings
from memgate.services.conversations import ConversationStore
from memgate.services.executor import Gateway
from memgate.services.memory import MemoryStore
from memgate.services.planner import Intake, Planner


def require_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    expected = get_settings().memory_api_key
    # With no key configured nobody gets in, instead of everybody.
    if not expected or not x_api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing API key")
    if not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing API key")


def get_gateway(request: Request) -> Gateway:
    return request.app.state.gateway


def get_planner(request: Request) -> Planner:
    return request.app.state.planner


def get_conversations(request: Request) -> ConversationStore:
    return request.app.state.conversations


def get_store(request: Request) -> MemoryStore:
    return request.app.state.store


def get_intake(request: Request) -> Intake:
    return request.app.state.intake


GatewayDep = Annotated[Gateway, Depends(get_gateway)]
ConversationsDep = Annotated[ConversationStore, Depends(get_conversations)]
StoreDep = Annotated[MemoryStore, Depends(get_store)]
IntakeDep = Annotated[Intake, Depends(get_intake)]
PlannerDep = Annotated[Planner, Depends(get_planner)]
