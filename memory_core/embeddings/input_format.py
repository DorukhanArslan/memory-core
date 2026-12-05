"""Text input formats used by the December memory embedding owner."""

import re

from memory_core.bootstrap._js import js_trim
from memory_core.config import EmbeddingInputFormat, MemoryConfig

_UNFORMATTED = EmbeddingInputFormat(query="", document="")
_MODEL_FORMATS = (
    (
        re.compile(r"(?:^|[/\\])(?:text-embedding-)?embeddinggemma(?:[-:._]|$)", re.I | re.ASCII),
        EmbeddingInputFormat(query="task: search result | query: ", document="title: none | text: "),
    ),
    (
        re.compile(r"(?:^|[/\\])nemotron-3(?:\.5)?-embed(?:[-:._]|$)", re.I | re.ASCII),
        EmbeddingInputFormat(query="query: ", document="passage: "),
    ),
)


def _model_format(model: str) -> EmbeddingInputFormat | None:
    name = js_trim(model)
    return next((value for pattern, value in _MODEL_FORMATS if pattern.search(name)), None)


def embedding_input_format_version(model: str) -> int:
    return 1 if _model_format(model) is not None else 0


def embedding_input_prefixes(config: MemoryConfig, model: str) -> EmbeddingInputFormat:
    """Resolve prefixes once per provider call. An explicit empty prefix disables its template."""
    if config.openclaw_version == "v2026.9.9":
        return _UNFORMATTED
    prefixes = config.embedding_input_format or _model_format(model) or _UNFORMATTED
    return EmbeddingInputFormat(config.embedding_query_instruction or prefixes.query, prefixes.document)
