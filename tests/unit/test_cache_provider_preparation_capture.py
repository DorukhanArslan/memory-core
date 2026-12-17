"""Input limits and dispatch must use the same admitted provider instance."""
from __future__ import annotations

import pytest

from memory_remains.config import EmbeddingInputFormat, MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


class BoundedProvider:
    provider_id = "captured-provider-test"
    model = "same-canonical-model"

    def __init__(self, maximum):
        self.max_input_tokens = maximum
        self.calls = []

    def embed_documents(self, texts):
        self.calls.append(list(texts))
        if any(len(text.encode()) > self.max_input_tokens for text in texts):
            raise RuntimeError("permanent local input-size refusal")
        return [[1, 0] for _ in texts]

    def embed_query(self, _text):
        raise AssertionError("Preparation must not execute a query")


@pytest.mark.parametrize("reload_during_discovery", [False, True])
def test_preparation_retains_the_provider_captured_for_document_dispatch(tmp_path, reload_during_discovery):
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    (root / "memory/source.md").write_text("abcdefghijklmnopqrstuvwxyz" * 4)
    admitted, replacement = BoundedProvider(8), BoundedProvider(1_000)
    store = SQLiteMemoryStore(MemoryConfig(root, flags=FeatureFlags(vector_search=True)), admitted)

    class ReloadingWorkspace(MemoryWorkspace):
        reloaded = False

        def discover_indexable_files(self):
            files = super().discover_indexable_files()
            if reload_during_discovery and not self.reloaded:
                self.reloaded = True
                store.embeddings = replacement
            return files

    assert store.reindex(ReloadingWorkspace(root)) == 1
    assert store.count_chunks() == 13
    assert admitted.calls and all(len(text.encode()) <= 8 for call in admitted.calls for text in call)
    assert replacement.calls == []
    assert store.index_identity() == {"status": "valid"}


def test_provider_limit_includes_the_model_document_prefix(tmp_path):
    text = "abcdefghijklmnopqrstuvwx"
    (tmp_path / "MEMORY.md").write_text(text)
    provider = BoundedProvider(32)
    provider.model = "embeddinggemma-300m"
    store = SQLiteMemoryStore(MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=True)), provider)
    store.reindex(MemoryWorkspace(tmp_path))
    assert provider.calls == [["title: none | text: abcdefghijkl", "title: none | text: mnopqrstuvwx"]]
    assert {row["text"] for row in store.read_published_index()["chunks"]} == {text[:12], text[12:]}


def test_batch_and_document_limits_count_prefix_bytes(tmp_path):
    (tmp_path / "MEMORY.md").write_text("abcdefghijklmnop")
    prefix = "🧠" * 999
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=True),
                          embedding_input_format=EmbeddingInputFormat(query="", document=prefix))
    provider = BoundedProvider(4004)
    SQLiteMemoryStore(config, provider).reindex(MemoryWorkspace(tmp_path))
    assert provider.calls == [[prefix + "abcdefgh"], [prefix + "ijklmnop"]]


@pytest.mark.parametrize("limit", [20, 23])
def test_oversized_prefix_or_first_character_stops_before_dispatch(tmp_path, limit):
    (tmp_path / "MEMORY.md").write_text("🧠")
    provider = BoundedProvider(limit)
    provider.model = "embeddinggemma-300m"
    store = SQLiteMemoryStore(MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=True)), provider)
    with pytest.raises(ValueError, match="document prefix"):
        store.reindex(MemoryWorkspace(tmp_path))
    assert not provider.calls
