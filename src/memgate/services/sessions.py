from sqlalchemy import text

from memgate.core.db import customer_session, system_session
from memgate.schemas.tools import SessionContext


async def ensure_customer(customer_id: str) -> None:
    async with system_session() as s:
        await s.execute(
            text(
                "INSERT INTO customers (customer_id) VALUES (:c) ON CONFLICT DO NOTHING"
            ),
            {"c": customer_id},
        )


async def new_session(customer_id: str) -> SessionContext:
    async with customer_session(customer_id) as s:
        session_id = (
            await s.execute(
                text(
                    "INSERT INTO sessions (customer_id) VALUES (:c) "
                    "RETURNING session_id"
                ),
                {"c": customer_id},
            )
        ).scalar_one()
    return SessionContext(session_id=str(session_id), customer_id=customer_id)
