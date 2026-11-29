from collections.abc import Callable, Iterable

from aec.executor.anthropic import AnthropicExecutor
from aec.executor.base import Executor
from aec.executor.gemini import GeminiExecutor
from aec.executor.mock import MockExecutor
from aec.executor.openai import OpenAIExecutor
from aec.models import LevelConfig

_OPENAI_PRESETS: dict[str, tuple[str | None, str]] = {
    "openai": (None, "OPENAI_API_KEY"),
    "openai_compatible": (None, "OPENAI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "klio": ("https://api.klio.tech/v1", "KLIO_API_KEY"),
}


def create_executor(
    provider: str,
    *,
    base_url: str | None = None,
    api_key_env: str | None = None,
    concurrency: int = 8,
) -> Executor:
    """Instantiate an Executor for the configured provider and optional endpoint settings."""
    key = provider.lower()
    if key == "anthropic":
        return AnthropicExecutor(concurrency=concurrency)
    if key in _OPENAI_PRESETS:
        preset_url, preset_key_env = _OPENAI_PRESETS[key]
        return OpenAIExecutor(
            base_url=base_url or preset_url,
            api_key_env=api_key_env or preset_key_env,
            concurrency=concurrency,
        )
    if key in {"google", "gemini"}:
        return GeminiExecutor(concurrency=concurrency)
    if key == "mock":
        return MockExecutor()
    raise ValueError(f"Unsupported provider {provider!r}.")


def create_executors_for_levels(
    levels: Iterable[LevelConfig],
    *,
    concurrency: int = 8,
    factory: Callable[..., Executor] | None = None,
) -> dict[str, Executor]:
    """Build per-level executors, sharing one instance per unique endpoint signature."""
    make = factory or create_executor
    by_endpoint: dict[tuple[str, str | None, str | None], Executor] = {}
    out: dict[str, Executor] = {}
    for lvl in levels:
        sig = (lvl.provider.lower(), lvl.base_url, lvl.api_key_env)
        if sig not in by_endpoint:
            by_endpoint[sig] = make(
                lvl.provider,
                base_url=lvl.base_url,
                api_key_env=lvl.api_key_env,
                concurrency=concurrency,
            )
        out[lvl.id] = by_endpoint[sig]
    return out
