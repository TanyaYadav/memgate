import os

from memgate.core.config import get_settings


class Mem0Index:
    """Thin adapter. infer=False means mem0 stores our text as-is and never calls an LLM."""

    def __init__(self, memory=None):
        self._m = memory or self._build()

    @staticmethod
    def _build():
        os.environ["MEM0_TELEMETRY"] = "false"
        from mem0 import Memory  # the only mem0 import in the project

        s = get_settings()
        return Memory.from_config(
            {
                "vector_store": {
                    "provider": "qdrant",
                    "config": {
                        "url": s.qdrant_url,
                        "collection_name": s.memory_collection,
                        "embedding_model_dims": s.embedding_dims,
                    },
                },
                "embedder": {
                    "provider": "openai",
                    "config": {"model": s.embedding_model, "api_key": s.openai_api_key},
                },
                # Required by mem0's constructor, but never called because infer=False.
                "llm": {
                    "provider": "openai",
                    "config": {"model": s.extractor_model, "api_key": s.openai_api_key},
                },
            }
        )

    @staticmethod
    def _items(res) -> list[dict]:
        return res["results"] if isinstance(res, dict) else res

    def add(self, customer_id: str, text: str, metadata: dict) -> str:
        res = self._m.add(text, user_id=customer_id, metadata=metadata, infer=False)
        return self._items(res)[0]["id"]

    def search(self, customer_id: str, query: str, limit: int) -> list[str]:
        res = self._m.search(query, top_k=limit, filters={"user_id": customer_id})
        return [i["id"] for i in self._items(res)]

    def delete(self, index_id: str) -> None:
        self._m.delete(index_id)
