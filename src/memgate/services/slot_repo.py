from sqlalchemy import text

from memgate.core.db import customer_session
from memgate.schemas.memory import SlotRow, Trust

_COLS = (
    "id::text AS id, slot, value, trust, confirmations, last_confirmed, "
    "source_ticket_id, mem0_id"
)


def _to_row(m) -> SlotRow:
    return SlotRow(
        m["id"],
        m["slot"],
        m["value"],
        Trust[m["trust"].upper()],
        m["confirmations"],
        m["last_confirmed"],
        m["source_ticket_id"],
        m["mem0_id"],
    )


class PgSlotRepo:
    """Every call runs inside customer_session, so row-level security applies."""

    async def get_active(self, customer_id, slot):
        async with customer_session(customer_id) as s:
            m = (
                (
                    await s.execute(
                        text(
                            f"SELECT {_COLS} FROM memory_slots "
                            "WHERE customer_id = :c AND slot = :sl AND status = 'active'"
                        ),
                        {"c": customer_id, "sl": slot},
                    )
                )
                .mappings()
                .one_or_none()
            )
        return _to_row(m) if m else None

    async def list_active(self, customer_id):
        async with customer_session(customer_id) as s:
            rows = (
                (
                    await s.execute(
                        text(
                            f"SELECT {_COLS} FROM memory_slots "
                            "WHERE customer_id = :c AND status = 'active' ORDER BY slot"
                        ),
                        {"c": customer_id},
                    )
                )
                .mappings()
                .all()
            )
        return [_to_row(m) for m in rows]

    async def confirm(self, customer_id, row_id):
        async with customer_session(customer_id) as s:
            await s.execute(
                text(
                    "UPDATE memory_slots SET confirmations = confirmations + 1, "
                    "last_confirmed = now() WHERE id = CAST(:i AS uuid) AND customer_id = :c"
                ),
                {"i": row_id, "c": customer_id},
            )

    async def write_active(
        self, customer_id, slot, value, trust, ticket_id, mem0_id, supersede_id=None
    ):
        async with customer_session(customer_id) as s:
            old = None
            if supersede_id:
                old = (
                    await s.execute(
                        text(
                            "UPDATE memory_slots SET status = 'superseded', valid_to = now() "
                            "WHERE id = CAST(:i AS uuid) AND customer_id = :c "
                            "AND status = 'active' RETURNING mem0_id"
                        ),
                        {"i": supersede_id, "c": customer_id},
                    )
                ).scalar_one_or_none()
            await s.execute(
                text(
                    "INSERT INTO memory_slots "
                    "(customer_id, slot, value, trust, status, source_ticket_id, mem0_id) "
                    "VALUES (:c, :sl, :v, :t, 'active', :tk, :m)"
                ),
                {
                    "c": customer_id,
                    "sl": slot,
                    "v": value,
                    "t": trust.name.lower(),
                    "tk": ticket_id,
                    "m": mem0_id,
                },
            )
        return old

    async def write_quarantined(self, customer_id, slot, value, trust, ticket_id):
        async with customer_session(customer_id) as s:
            await s.execute(
                text(
                    "INSERT INTO memory_slots "
                    "(customer_id, slot, value, trust, status, source_ticket_id) "
                    "VALUES (:c, :sl, :v, :t, 'quarantined', :tk)"
                ),
                {
                    "c": customer_id,
                    "sl": slot,
                    "v": value,
                    "t": trust.name.lower(),
                    "tk": ticket_id,
                },
            )
