from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from memgate.core.config import get_settings

AUDIT_LOCK_KEY = 727_001  # arbitrary constant for the audit-chain advisory lock


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def _sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


@asynccontextmanager
async def customer_session(customer_id: str) -> AsyncGenerator[AsyncSession]:
    """One transaction scoped to a single customer; sets app.customer_id so RLS applies.

    customer_id must come from the authenticated session, never from LLM-supplied arguments.
    Commits on clean exit, rolls back on exception.
    """
    async with _sessionmaker()() as s, s.begin():
        # is_local=true: the setting dies with the transaction, so a pooled connection never leaks it
        await s.execute(
            text("SELECT set_config('app.customer_id', :cid, true)"),
            {"cid": customer_id},
        )
        yield s


@asynccontextmanager
async def system_session() -> AsyncGenerator[AsyncSession]:
    """One transaction with no customer scope (see module docstring)."""
    async with _sessionmaker()() as s, s.begin():
        yield s


async def lock_audit_chain(s: AsyncSession) -> None:
    """Serialise audit appends until this transaction ends (keeps the hash chain consistent).

    Call it, then read the latest row_hash, then insert the next row, all in the same transaction.
    """
    await s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": AUDIT_LOCK_KEY})


async def dispose_engine() -> None:
    """Close the pool. Call on app shutdown, and between tests that use different event loops."""
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
    _sessionmaker.cache_clear()
    get_engine.cache_clear()
