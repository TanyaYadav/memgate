import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

SCHEMA_VERSION = "v4"  # bump whenever the fields or the extractor prompt change

Lang = Literal["en", "de", "fr", "es", "hi", "ja", "zh", "pt"]  # allowlist
ORDER_ID = re.compile(r"O-[0-9]{4}")  # [0-9], not \d, so look-alike digits don't pass


class CustomerFacts(BaseModel):
    """The only thing the extractor may produce. Everything is a closed set or null."""

    model_config = ConfigDict(extra="forbid")  # unknown fields rejected

    plan: Literal["free", "pro", "enterprise"] | None = None
    region: Literal["us", "eu", "apac"] | None = None
    product: Literal["api", "dashboard", "billing"] | None = None
    issue_type: Literal["bug", "billing", "access", "how_to"] | None = None
    sentiment: Literal["calm", "frustrated", "angry"] | None = None
    preferred_language: Lang | None = None

    # The next four describe this ticket, not the customer, and are never stored in memory.
    request: (
        Literal["refund", "order_status", "reset_access", "how_to", "other"] | None
    ) = None
    order_id: str | None = None
    doc_topic: (
        Literal[
            "api_keys",
            "billing",
            "account_access",
            "team",
            "data_export",
            "usage",
            "other",
        ]
        | None
    ) = None

    # Only meaningful mid-conversation: is the customer answering a yes/no question
    # the agent just asked?
    confirmation: Literal["yes", "no"] | None = None

    @field_validator("order_id")
    @classmethod
    def _order_id_shape(cls, v: str | None) -> str | None:
        # A malformed id becomes null instead of failing the whole extraction.
        return v if v is None or ORDER_ID.fullmatch(v) else None


class ExtractionResult(BaseModel):
    facts: CustomerFacts
    status: Literal["ok", "rejected"]
    model: str
    latency_ms: int
    error: str | None = None  # exception class name only, never model output
