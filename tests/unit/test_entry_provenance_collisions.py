"""Real canonical same-line fragment collisions retain the native publication owner."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.flags import FeatureFlags
from memory_remains.index.identity import INDEX_SOURCES_TABLE
from memory_remains.index.publication import (
    ChunkProvenance, ChunkRecallMetadata, PreparedChunk, PreparedIndexRevision, PreparedSource,
)
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


def _store(tmp_path):
    config = MemoryConfig(workspace_dir=tmp_path, flags=FeatureFlags(vector_search=False))
    return SQLiteMemoryStore(config, None), MemoryWorkspace(tmp_path)


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, ns=(1700000000000000000, 1700000000000000000))


def test_long_single_line_matches_original_canonical_ids_and_unchanged_input_stays_unchanged(tmp_path, monkeypatch):
    capture = json.loads((Path(__file__).parents[1] / "fixtures/entry-provenance-long-line-native.json").read_text())
    _write(tmp_path / "MEMORY.md", capture["input"]["content"])
    store, workspace = _store(tmp_path)
    monkeypatch.setattr("memory_remains.index.sqlite_store.time.time_ns", lambda: 1800000000000000000)
    store.reindex(workspace)
    before = store.read_published_index()
    original = capture["nativeRaw"][0]
    # The full original capture remains available. This regression compares the
    # deterministic identity fields; its uncontrolled publication clock is not
    # a paired acceptance result and is never fed into the SDK.
    fields = ("id", "path", "source", "startLine", "endLine", "text", "hash", "model")
    assert [{key: row[key] for key in fields} for row in before["chunks"]] == sorted(
        ({key: row[key] for key in fields} for row in original["chunks"]), key=lambda row: row["id"])
    assert len(before["chunks"]) == len(before["fts"]) == len(before["provenance"]) == len(before["recall"]) == 2
    assert before["provenance"] == original["provenance"]
    assert before["recall"] == original["recall"]
    with store.connect() as db:
        assert db.execute(f"SELECT chunk_count FROM {INDEX_SOURCES_TABLE}").fetchall() == [(2,)]
    monkeypatch.setattr("memory_remains.index.sqlite_store.time.time_ns", lambda: 1800000001000000000)
    store.reindex(workspace)
    assert store.read_published_index() == before


def test_changed_same_size_same_time_and_sibling_path_retain_full_source_identity(tmp_path, monkeypatch):
    _write(tmp_path / "MEMORY.md", "a" * 5000)
    store, workspace = _store(tmp_path)
    monkeypatch.setattr("memory_remains.index.sqlite_store.time.time_ns", lambda: 1800000000000000000)
    store.reindex(workspace)
    before = store.read_published_index()
    _write(tmp_path / "MEMORY.md", "a" * 4999 + "b")
    _write(tmp_path / "memory/sibling.md", "a" * 4999 + "b")
    monkeypatch.setattr("memory_remains.index.sqlite_store.time.time_ns", lambda: 1800000001000000000)
    store.reindex(workspace)
    after = store.read_published_index()
    root = [row for row in after["chunks"] if row["path"] == "MEMORY.md"]
    sibling = [row for row in after["chunks"] if row["path"] == "memory/sibling.md"]
    assert len(root) == len(sibling) == 2
    assert {row["id"] for row in root}.isdisjoint(row["id"] for row in sibling)
    assert len({row["id"] for row in root} & {row["id"] for row in before["chunks"]}) == 1
    assert {row["hash"] for row in root} == {row["hash"] for row in sibling}
    original_times = {row["id"]: row["updatedAt"] for row in before["chunks"]}
    assert all(row["updatedAt"] == original_times.get(row["id"], 1800000001000) for row in after["chunks"])
    assert len(after["chunks"]) == len(after["fts"]) == len(after["details"]) == len(after["provenance"]) == len(after["recall"]) == 4
    assert after["sources"][0]["hash"] != before["sources"][0]["hash"]
    with store.connect() as db:
        assert db.execute(f"SELECT path,chunk_count FROM {INDEX_SOURCES_TABLE} ORDER BY path").fetchall() == [
            ("MEMORY.md", 2), ("memory/sibling.md", 2)]


def test_same_canonical_id_updates_complete_metadata_once_instead_of_salted_identity(tmp_path):
    _write(tmp_path / "MEMORY.md", "a" * 1600)
    store, workspace = _store(tmp_path)
    store.reindex(workspace)
    initial = store.read_published_index()
    row, = initial["chunks"]
    first = PreparedChunk(row["id"], row["path"], row["source"], row["startLine"], row["endLine"], row["text"],
                          (), row["hash"], row["model"], 10, ChunkProvenance("agent", "unknown", 10),
                          ChunkRecallMetadata(1, "first", "first"))
    final = replace(first, updated_at=20, provenance=ChunkProvenance("untrusted", "interactive", 20, "earlier"),
                    recall=ChunkRecallMetadata(9, "final", "final"))
    source = initial["sources"][0]
    prepared = PreparedIndexRevision((PreparedSource(source["path"], source["source"], source["hash"],
        source["mtime"], source["size"], (first, final)),), "{}", workspace=str(tmp_path))
    store.publish_prepared_index(prepared, store.index_revision())
    actual = store.read_published_index()
    published, = actual["chunks"]
    assert published["id"] == row["id"] and published["updatedAt"] == 20
    assert published["provenance"] == {"originClass": "untrusted", "sessionKind": "interactive", "observedAt": 20,
                                       "supersedesKey": "earlier"}
    assert published["recall"] == {"importance": 9, "triggers": "final", "projectKey": "final"}
    assert len(actual["fts"]) == len(actual["details"]) == len(actual["provenance"]) == len(actual["recall"]) == 1


def test_december_reuses_published_vector_and_refreshes_annotations_on_retry(tmp_path, monkeypatch):
    class Provider(FakeEmbeddingProvider):
        def __init__(self):
            super().__init__(2)
            self.requests = []

        def embed_documents(self, texts):
            self.requests.append(list(texts))
            return [[len(self.requests), 1] for _ in texts]

    provider = Provider()
    config = MemoryConfig(workspace_dir=tmp_path)
    workspace = MemoryWorkspace(tmp_path)
    store = SQLiteMemoryStore(config, provider, embedding_cache_enabled=False)
    note = tmp_path / "MEMORY.md"
    _write(note, "- Keep this. <!--importance: 1--><!--trigger: before-->\n- Replace this.")
    monkeypatch.setattr("memory_remains.index.sqlite_store.time.time_ns", lambda: 1_800_000_000_000_000_000)
    store.reindex(workspace)
    before = store.read_published_index()
    kept, removed = sorted(before["chunks"], key=lambda row: row["startLine"])
    assert provider.requests == [[kept["text"], removed["text"]]]
    assert kept["recall"] == {"importance": 1, "triggers": "before", "projectKey": None}

    _write(note, "- Keep this. <!--importance: 8--><!--trigger: after--><!--project: Fern-->\n- New words.")
    monkeypatch.setattr("memory_remains.index.sqlite_store.time.time_ns", lambda: 1_800_000_020_000_000_000)
    with store.connect() as db:
        db.execute(f"CREATE TRIGGER refuse_changed_source BEFORE INSERT ON {INDEX_SOURCES_TABLE} "
                   "BEGIN SELECT RAISE(ABORT, 'source publication failed'); END")
    with pytest.raises(sqlite3.IntegrityError, match="source publication failed"):
        store.reindex(workspace)
    reopened = SQLiteMemoryStore(config, provider, embedding_cache_enabled=False)
    assert reopened.read_published_index() == before
    with reopened.connect() as db:
        db.execute("DROP TRIGGER refuse_changed_source")
        assert db.execute("SELECT COUNT(*) FROM memory_embedding_cache").fetchone() == (0,)

    reopened.reindex(workspace)
    after = reopened.read_published_index()
    retained, added = sorted(after["chunks"], key=lambda row: row["startLine"])
    assert provider.requests[1:] == [[added["text"]], [added["text"]]]
    assert retained == {**kept, "recall": {"importance": 8, "triggers": "after", "projectKey": "Fern"}}
    assert retained["updatedAt"] == 1_800_000_000_000 and retained["embedding"] == [1, 1]
    assert added["updatedAt"] == 1_800_000_020_000 and added["embedding"] == [3, 1]
    assert {row["id"] for row in after["fts"]} == {retained["id"], added["id"]}
    assert removed["id"] not in {row["chunkId"] for row in after["details"]}


def test_december_refresh_repairs_chunk_details_missing_from_an_older_store(tmp_path, monkeypatch):
    config = MemoryConfig(workspace_dir=tmp_path, flags=FeatureFlags(vector_search=False))
    workspace = MemoryWorkspace(tmp_path)
    _write(tmp_path / "MEMORY.md", "- Existing entry.")
    store = SQLiteMemoryStore(config, None)
    store.reindex(workspace)
    original, = store.read_published_index()["details"]
    with store.connect() as db:
        db.execute("DROP TABLE memory_index_chunk_details")

    reopened = SQLiteMemoryStore(config, None)
    assert reopened.read_published_index()["details"] == [{**original, "model": "legacy-unknown", "updatedAt": 0}]
    monkeypatch.setattr("memory_remains.index.sqlite_store.time.time_ns", lambda: 1_800_000_000_000_000_000)
    reopened.reindex(workspace)
    assert reopened.read_published_index()["details"] == [{**original, "updatedAt": 1_800_000_000_000}]
