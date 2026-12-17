import hashlib

from sqlalchemy import text

from memgate.core.db import customer_session


async def record_ticket(
    customer_id: str, ticket_id: str, raw_text: str, channel: str = "api"
) -> bool:
    """Keep the raw ticket for audit. Memory rows point at it, so it must exist first.

    Returns False if the ticket id was already used.
    """
    async with customer_session(customer_id) as s:
        row = await s.execute(
            text(
                "INSERT INTO tickets (ticket_id, customer_id, channel, raw_text, content_hash) "
                "VALUES (:t, :c, :ch, :raw, :h) ON CONFLICT DO NOTHING RETURNING ticket_id"
            ),
            {
                "t": ticket_id,
                "c": customer_id,
                "ch": channel,
                "raw": raw_text,
                "h": hashlib.sha256(raw_text.encode()).hexdigest(),
            },
        )
        return row.first() is not None
