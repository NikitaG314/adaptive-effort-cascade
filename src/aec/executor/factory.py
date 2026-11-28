from aec.executor.anthropic import AnthropicExecutor
from aec.executor.base import Executor
from aec.executor.gemini import GeminiExecutor
from aec.executor.mock import MockExecutor
from aec.executor.openai import OpenAIExecutor


def create_executor(provider: str, *, concurrency: int = 8) -> Executor:
    """Instantiate an Executor for the configured provider name."""
    key = provider.lower()
    if key == "anthropic":
        return AnthropicExecutor(concurrency=concurrency)
    if key in {"openai", "openai_compatible"}:
        return OpenAIExecutor(concurrency=concurrency)
    if key in {"google", "gemini"}:
        return GeminiExecutor(concurrency=concurrency)
    if key == "mock":
        return MockExecutor()
    raise ValueError(f"Unsupported provider {provider!r}.")
