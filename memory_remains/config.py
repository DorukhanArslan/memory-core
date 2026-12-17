from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from memory_remains.flags import FeatureFlags
from memory_remains.project_name import workspace_state_dir


# The watcher debounce in OpenClaw src/agents/memory-search.ts.
DEFAULT_MEMORY_WATCH_DEBOUNCE_MS = 1500

SAFE_AGENT_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class EmbeddingInputFormat:
    """Text prepended before query and document embeddings in the December profile."""

    query: str
    document: str


@dataclass(frozen=True)
class MemoryConfig:
    workspace_dir: Path
    agent_id: str = "main"
    store_path: Path | None = None
    citation_mode: str = "auto"
    memory_get_max_chars: int = 12_000
    memory_get_default_lines: int = 120
    # Hosts can override the search weights and reranking policy.
    vector_weight: float = 0.7
    text_weight: float = 0.3
    mmr_enabled: bool = True
    mmr_lambda: float = 0.7
    temporal_decay_enabled: bool = True
    temporal_decay_half_life_days: float = 30.0
    flags: FeatureFlags | None = None
    # Whether the memory tools search indexed session transcripts (OpenClaw
    # `memory.search.sources` containing "sessions"). Off: `corpus=sessions` is refused and a
    # search without a corpus covers memory files only. The index itself is the host's:
    # sessions are indexed when the workspace is given a state directory.
    session_search: bool = True
    # Resolved memorySearch.query defaults used by the raw model-facing tool.
    # Append new options so existing positional construction keeps its meaning.
    # Convenience clients may still pass their own explicit limits.
    search_max_results: int = 6
    search_min_score: float = 0.35
    embedding_input_format: EmbeddingInputFormat | None = None
    embedding_query_instruction: str | None = None

    def effective_flags(self) -> FeatureFlags:
        """Resolve feature flags; explicit `flags` wins over legacy booleans."""
        if self.flags is not None:
            return self.flags
        return FeatureFlags(
            mmr=self.mmr_enabled,
            temporal_decay=self.temporal_decay_enabled,
        )

    def resolved_store_path(self) -> Path:
        """Return the configured index path or the workspace path for this agent."""
        if self.store_path is not None:
            return self.store_path
        if not SAFE_AGENT_ID_RE.match(self.agent_id):
            raise ValueError(f"agent_id is not filename-safe: {self.agent_id}")
        return workspace_state_dir(self.workspace_dir) / f"{self.agent_id}.sqlite"
