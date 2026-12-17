from langchain.chat_models import init_chat_model

from memgate.core.config import get_settings


def chat_model(name: str | None = None, provider: str | None = None, **kwargs):
    s = get_settings()
    provider = (provider or s.llm_provider).lower()
    key = {"openai": s.openai_api_key, "anthropic": s.anthropic_api_key}.get(provider)
    return init_chat_model(
        name or s.extractor_model,
        model_provider=provider,
        **({"api_key": key} if key else {}),
        **kwargs,
    )
