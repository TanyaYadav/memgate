import time
from typing import Any

from sqlalchemy import text

from memgate.core.config import get_settings
from memgate.core.db import system_session
from memgate.prompts.extractor import (
    EXTRACTOR_CONTEXT_TEMPLATE,
    EXTRACTOR_SYSTEM_PROMPT,
    EXTRACTOR_USER_TEMPLATE,
)
from memgate.schemas.facts import SCHEMA_VERSION, CustomerFacts, ExtractionResult

MAX_TICKET_CHARS = 8000
MAX_CONTEXT_CHARS = 1000


def build_user_message(ticket_text: str, context: str | None = None) -> str:
    body = ticket_text[:MAX_TICKET_CHARS].replace("</ticket>", "")
    message = EXTRACTOR_USER_TEMPLATE.format(ticket=body)
    if context:
        shown = context[:MAX_CONTEXT_CHARS].replace("</agent_message>", "")
        message = EXTRACTOR_CONTEXT_TEMPLATE.format(context=shown) + message
    return message


class Extractor:
    def __init__(self, chain: Any, model: str):
        self.chain = chain
        self.model = model

    @classmethod
    def from_settings(cls, provider: str | None = None, model: str | None = None):
        """Switch providers via LLM_PROVIDER / EXTRACTOR_MODEL in .env."""
        from memgate.core.llm import chat_model  # lazy: unit tests don't need langchain

        name = model or get_settings().extractor_model
        chat = chat_model(name, provider, temperature=0, max_tokens=1024)
        return cls(chat.with_structured_output(CustomerFacts), name)

    async def extract(
        self, ticket_text: str, context: str | None = None
    ) -> ExtractionResult:
        start = time.perf_counter()
        messages = [
            ("system", EXTRACTOR_SYSTEM_PROMPT),
            ("human", build_user_message(ticket_text, context)),
        ]
        try:
            raw = await self.chain.ainvoke(messages)
            facts, status, error = CustomerFacts.model_validate(raw), "ok", None
        except Exception as e:  # fail closed: empty facts, never a crash
            facts, status, error = CustomerFacts(), "rejected", type(e).__name__
        return ExtractionResult(
            facts=facts,
            status=status,
            model=self.model,
            latency_ms=int((time.perf_counter() - start) * 1000),
            error=error,
        )


async def record_run(ticket_id: str, result: ExtractionResult) -> str:
    """Log one run to extraction_runs. The ticket row must already exist (FK)."""
    async with system_session() as s:
        return str(
            (
                await s.execute(
                    text("""
                        INSERT INTO extraction_runs
                          (ticket_id, model, schema_version, output_json,
                           validation_status, latency_ms)
                        VALUES
                          (:t, :m, :v, CAST(:o AS jsonb), :st, :l)
                        RETURNING run_id
                        """),
                    {
                        "t": ticket_id,
                        "m": result.model,
                        "v": SCHEMA_VERSION,
                        "o": result.facts.model_dump_json(),
                        "st": result.status,
                        "l": result.latency_ms,
                    },
                )
            ).scalar_one()
        )
