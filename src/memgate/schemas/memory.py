from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from typing import Literal


class Trust(IntEnum):  # lower value = less trusted
    EXTRACTED = 0
    TRUSTED = 1


WriteAction = Literal["insert", "confirm", "replace", "quarantine"]


@dataclass(frozen=True)
class SlotRow:
    id: str
    slot: str
    value: str
    trust: Trust
    confirmations: int
    last_confirmed: datetime
    source_ticket_id: str | None
    mem0_id: str | None
