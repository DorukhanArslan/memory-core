"""Embedding provider adapters."""

from memory_remains.embeddings.base import EmbeddingProvider, FakeEmbeddingProvider
from memory_remains.embeddings.openai_compatible import OpenAICompatibleEmbeddingProvider

__all__ = [
    "EmbeddingProvider",
    "FakeEmbeddingProvider",
    "OpenAICompatibleEmbeddingProvider",
]
