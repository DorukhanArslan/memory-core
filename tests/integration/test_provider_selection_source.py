"""Measure automatic keyword fallback and explicit embedding failures on the same note."""

import json

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.index.sqlite_store import MemoryIndexRequiresFullReindexError


class Provider:
    provider_id = "openai"
    model = "fixture"

    def __init__(self):
        self.queries = 0
        self.query_failed = False

    def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text):
        self.queries += 1
        if self.query_failed:
            raise ValueError("Query embedding failed")
        return [1.0, 0.0]


def test_embedding_provider_selection(tmp_path, run_openclaw_probe):
    note = tmp_path / "note.md"
    note.write_text("Alpha topic\n\nKeep this note.\n")
    run_openclaw_probe(
        tmp_path, "extensions/memory-core/src/memory", "openclaw_provider_selection.probe.ts",
        PROVIDER_CASE_DIR=str(tmp_path),
    )
    native = json.loads((tmp_path / "observed.json").read_bytes())
    root = tmp_path / "sdk"
    root.mkdir()
    (root / "MEMORY.md").write_bytes(note.read_bytes())
    provider = Provider()

    def open_memory(**options):
        return Memory.from_workspace(root, initialize=False, **options)

    def paths(memory):
        return [hit.path for hit in memory.store.search("Alpha topic")]

    required = MemoryConfig(root, flags=FeatureFlags(vector_search=True))
    with pytest.raises(ValueError, match="vector_search is enabled"):
        open_memory(config=required)
    assert not required.resolved_store_path().exists()
    cold_paths = paths(open_memory())
    indexed = open_memory(embedding_provider=provider)
    before = indexed.store.read_published_index()
    assert before["chunks"]
    provider.query_failed = True
    with pytest.raises(ValueError, match="Query embedding failed"):
        paths(indexed)
    provider.query_failed = False
    fallback = open_memory()
    with pytest.raises(MemoryIndexRequiresFullReindexError, match="embedding provider"):
        fallback.store.reindex(fallback.workspace, force=True)
    preserved = before == fallback.store.read_published_index()
    fallback_paths = paths(fallback)
    restored = open_memory(embedding_provider=provider)
    initial_queries = provider.queries
    restored_paths = paths(restored)
    observed = {
        "requiredRejected": True, "requiredRows": 0, "coldPaths": cold_paths,
        "runtimeRejected": True, "syncRejected": True, "syncPreservedRows": preserved,
        "fallbackPaths": fallback_paths, "restoredPaths": restored_paths,
        "restoredQueried": provider.queries > initial_queries,
    }
    assert observed == native == {
        "requiredRejected": True, "requiredRows": 0, "coldPaths": ["MEMORY.md"],
        "runtimeRejected": True, "syncRejected": True, "syncPreservedRows": True,
        "fallbackPaths": ["MEMORY.md"], "restoredPaths": ["MEMORY.md"], "restoredQueried": True,
    }
