from __future__ import annotations

import httpx


class OpenAICompatibleEmbeddingProvider:
    """Use the provider's native vector size or request a fixed output dimension."""

    provider_id = "openai-compatible"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 30.0,
        max_input_tokens: int | float | None = None,
        output_dimensions: int | None = None,
    ):
        if not api_key:
            raise ValueError("api_key is required for OpenAI-compatible embeddings")
        if output_dimensions is not None and (type(output_dimensions) is not int or output_dimensions < 1):
            raise ValueError("output_dimensions must be a positive integer")
        self.output_dimensions = output_dimensions
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_input_tokens = max_input_tokens

    def cache_key_data(self) -> dict[str, str | int]:
        # Hashed into the index identity's providerKey, so an index built for
        # another endpoint pauses search (OpenClaw openai memory-embedding-adapter
        # cacheKeyData; the API key is never part of it).
        identity: dict[str, str | int] = {"provider": self.provider_id, "baseUrl": self.base_url, "model": self.model}
        if self.output_dimensions is not None:
            identity["outputDimensionality"] = self.output_dimensions
        return identity

    def _embed(self, inputs: list[str]) -> list[list[float]]:
        body = {"model": self.model, "input": inputs}
        if self.output_dimensions is not None:
            body["dimensions"] = self.output_dimensions
        response = httpx.post(
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=body,
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        vectors = [
            item["embedding"]
            for item in sorted(payload["data"], key=lambda item: item["index"])
        ]
        from memory_remains.index.embedding_cache import validate_memory_embedding_batch

        validate_memory_embedding_batch(vectors, len(inputs), self.output_dimensions)
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text])[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)
