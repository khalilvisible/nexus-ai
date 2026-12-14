from .anthropic import AnthropicAdapter
from .base import ChatResult, ModelInfo, ProviderAdapter, ProviderError, ToolCall
from .gemini import GeminiAdapter
from .ollama import OllamaAdapter
from .openai_compatible import OpenAICompatibleAdapter

__all__ = [
    "AnthropicAdapter",
    "ChatResult",
    "GeminiAdapter",
    "ModelInfo",
    "OllamaAdapter",
    "OpenAICompatibleAdapter",
    "ProviderAdapter",
    "ProviderError",
    "ToolCall",
    "get_adapter",
]


def get_adapter(provider) -> ProviderAdapter:  # noqa: ANN001 - avoids a model import cycle
    adapters = {
        "ollama": OllamaAdapter,
        "openai_compatible": OpenAICompatibleAdapter,
        "gemini": GeminiAdapter,
        "anthropic": AnthropicAdapter,
    }
    adapter_class = adapters.get(provider.kind)
    if not adapter_class:
        raise ProviderError(f"Unsupported provider kind: {provider.kind}")
    return adapter_class(provider)
