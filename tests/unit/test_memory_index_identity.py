import json
import sqlite3
from pathlib import Path

from memory_remains.config import MemoryConfig
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.embeddings.openai_compatible import OpenAICompatibleEmbeddingProvider
from memory_remains.flags import FeatureFlags
from memory_remains.index.identity import (
    MEMORY_CHUNKING_VERSION,
    MEMORY_INDEX_META_KEY,
    MEMORY_INDEX_PROVENANCE_VERSION,
    hash_text,
    resolve_configured_scope_hash,
)
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY
from memory_remains.supplements import StaticMemoryCorpusSupplement
from memory_remains.tools.memory_search import (
    memory_search,
    memory_search_tool_cooldown_key,
    read_memory_search_tool_cooldown,
)
from memory_remains.workspace import MemoryWorkspace

FTS_ONLY = FeatureFlags(vector_search=False)
# A store that was never indexed: the metadata is missing, no configuration change is needed.
PAUSED_WARNING = (
    "Tell the user: memory search is paused because the memory index metadata is missing "
    "(index metadata is missing); no configuration change is needed."
)


def _workspace(tmp_path: Path) -> MemoryWorkspace:
    (tmp_path / "MEMORY.md").write_text("- Glacier storage keeps backups cold.\n", encoding="utf-8")
    return MemoryWorkspace(tmp_path)


def _config(tmp_path: Path, **kwargs) -> MemoryConfig:
    return MemoryConfig(workspace_dir=tmp_path, store_path=tmp_path / "index.sqlite", **kwargs)


def _stored_meta(store: SQLiteMemoryStore) -> str:
    with sqlite3.connect(store.path) as db:
        return db.execute(
            "SELECT value FROM memory_index_meta WHERE key = ?", (MEMORY_INDEX_META_KEY,)
        ).fetchone()[0]


def test_reindex_writes_upstream_shaped_meta_for_fts_only(tmp_path):
    store = SQLiteMemoryStore(_config(tmp_path, flags=FTS_ONLY), None)
    store.reindex(_workspace(tmp_path))

    raw = _stored_meta(store)
    assert json.loads(raw) == {
        "model": "fts-only",
        "provider": "none",
        "providerKey": hash_text('{"provider":"none","model":"fts-only"}'),
        "sources": ["memory", "sessions"],
        "scopeHash": resolve_configured_scope_hash(),
        "chunkTokens": 400,
        "chunkOverlap": 80,
        "chunkingVersion": MEMORY_CHUNKING_VERSION,
        "embeddingInputFormatVersion": 0,
        "ftsTokenizer": "unicode61",
        "provenanceVersion": MEMORY_INDEX_PROVENANCE_VERSION,
    }
    assert raw.startswith('{"model":"fts-only","provider":"none","providerKey":')
    assert store.index_identity() == {"status": "valid"}


def test_reindex_records_vector_dims_for_embedded_indexes(tmp_path):
    store = SQLiteMemoryStore(_config(tmp_path), FakeEmbeddingProvider(dimensions=12))
    store.reindex(_workspace(tmp_path))

    meta = json.loads(_stored_meta(store))
    assert (meta["provider"], meta["model"], meta["vectorDims"]) == (
        "fake",
        "fake-deterministic",
        12,
    )
    assert meta["providerKey"] == hash_text('{"provider":"fake","model":"fake-deterministic"}')


def test_never_indexed_store_pauses_until_reindex(tmp_path):
    cfg = _config(tmp_path, flags=FTS_ONLY)
    workspace = _workspace(tmp_path)
    store = SQLiteMemoryStore(cfg, None)

    assert store.index_identity() == {
        "status": "missing",
        "reason": "index metadata is missing",
        "code": "metadata_missing",
        "owner": "openclaw",
    }
    assert store.search("glacier") == []
    paused = memory_search(cfg, store, query="glacier", corpus="memory")
    assert paused["error"] == "index metadata is missing"
    assert paused["warning"] == PAUSED_WARNING
    assert paused["unavailable"] is True

    store.reindex(workspace)
    assert [
        hit["path"] for hit in memory_search(cfg, store, query="glacier", corpus="memory")["results"]
    ] == [
        "MEMORY.md"
    ]


def test_legacy_store_without_meta_table_is_missing_until_reindex(tmp_path):
    # A store written before index metadata existed: chunks, no meta table.
    path = tmp_path / "index.sqlite"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE chunks (id TEXT PRIMARY KEY, path TEXT NOT NULL, start_line INTEGER "
            "NOT NULL, end_line INTEGER NOT NULL, source TEXT NOT NULL, text TEXT NOT NULL, "
            "embedding TEXT NOT NULL)"
        )
        db.execute("CREATE VIRTUAL TABLE chunks_fts USING fts5(id UNINDEXED, text)")
        db.execute(
            "INSERT INTO chunks VALUES ('c1', 'MEMORY.md', 1, 1, 'memory', 'Glacier note', '[]')"
        )
        db.execute("INSERT INTO chunks_fts VALUES ('c1', 'Glacier note')")
    cfg = _config(tmp_path, flags=FTS_ONLY)
    store = SQLiteMemoryStore(cfg, None)

    assert store.index_identity()["reason"] == "index metadata is missing"
    assert memory_search(cfg, store, query="glacier")["error"] == "index metadata is missing"
    store.reindex(_workspace(tmp_path))
    assert memory_search(cfg, store, query="glacier")["results"]


def test_switching_between_fts_only_and_embeddings_pauses_search(tmp_path):
    workspace = _workspace(tmp_path)
    SQLiteMemoryStore(_config(tmp_path, flags=FTS_ONLY), None).reindex(workspace)

    vector = SQLiteMemoryStore(_config(tmp_path), FakeEmbeddingProvider())
    assert vector.index_identity()["reason"] == (
        "index was built for model fts-only, expected fake-deterministic"
    )

    vector.reindex(workspace)
    # vector_search=False makes the index FTS-only even with an embedder passed.
    fts = SQLiteMemoryStore(_config(tmp_path, flags=FTS_ONLY), FakeEmbeddingProvider())
    assert fts.index_identity()["reason"] == (
        "index was built for model fake-deterministic, expected fts-only"
    )


def test_embedding_endpoint_change_is_a_provider_settings_change(tmp_path):
    # An empty workspace indexes no chunks, so no embedding request is made.
    cfg = _config(tmp_path)
    first = OpenAICompatibleEmbeddingProvider(
        api_key="test-key", model="text-embedding-3-small", base_url="https://a.example/v1"
    )
    SQLiteMemoryStore(cfg, first).reindex(MemoryWorkspace(tmp_path))
    moved = OpenAICompatibleEmbeddingProvider(
        api_key="other-key", model="text-embedding-3-small", base_url="https://b.example/v1"
    )
    same = OpenAICompatibleEmbeddingProvider(
        api_key="other-key", model="text-embedding-3-small", base_url="https://a.example/v1/"
    )

    assert SQLiteMemoryStore(cfg, moved).index_identity() == {
        "status": "mismatched",
        "reason": "index provider settings changed",
        "code": "provider_settings",
        "owner": "configuration",
    }
    # The API key is not part of the identity.
    assert SQLiteMemoryStore(cfg, same).index_identity() == {"status": "valid"}
    assert "other-key" not in _stored_meta(SQLiteMemoryStore(cfg, first))


def test_corrupt_meta_reads_as_missing(tmp_path):
    cfg = _config(tmp_path, flags=FTS_ONLY)
    store = SQLiteMemoryStore(cfg, None)
    store.reindex(_workspace(tmp_path))
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE memory_index_meta SET value = '{not json' WHERE key = ?",
                   (MEMORY_INDEX_META_KEY,))

    assert store.index_identity()["status"] == "missing"


def test_paused_search_records_no_cooldown_and_still_searches_supplements(tmp_path):
    cfg = _config(tmp_path, flags=FTS_ONLY)
    store = SQLiteMemoryStore(cfg, None)
    wiki = StaticMemoryCorpusSupplement(
        [{"corpus": "wiki", "path": "w.md", "score": 1, "snippet": "glacier wiki"}]
    )

    paused_all = memory_search(cfg, store, query="glacier", corpus="all", supplements=[wiki])
    wiki_only = memory_search(cfg, store, query="glacier", corpus="wiki", supplements=[wiki])

    # With corpus=all another corpus can succeed while memory needs repair: the wiki hits
    # come back, the paused memory corpus is reported with its warning and action.
    assert [item["path"] for item in paused_all["results"]] == ["w.md"]
    assert paused_all["corpora"] == [
        {"corpus": "memory", "outcome": "unavailable", "error": "index metadata is missing"},
        {"corpus": "wiki", "outcome": "ok"},
    ]
    assert PAUSED_WARNING in paused_all["warning"]
    assert paused_all["action"] == "Tell the user to run: SQLiteMemoryStore.reindex(workspace)."
    assert "unavailable" not in paused_all
    assert [item["path"] for item in wiki_only["results"]] == ["w.md"]
    assert read_memory_search_tool_cooldown(memory_search_tool_cooldown_key(cfg, store)) is None


def test_paused_action_names_the_runtime(tmp_path):
    cfg = _config(tmp_path, flags=FTS_ONLY)
    store = SQLiteMemoryStore(cfg, None)

    memory_remains = memory_search(cfg, store, query="glacier", corpus="memory")
    compat = memory_search(
        cfg,
        store,
        query="glacier",
        corpus="memory",
        runtime_identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY,
    )

    assert memory_remains["action"] == (
        "Tell the user to run: SQLiteMemoryStore.reindex(workspace)."
    )
    assert compat["action"] == (
        "Tell the user to run: openclaw memory status --index --agent main. Rebuilding uses "
        "keyword indexing only and does not call an embedding provider."
    )
    assert memory_remains["debug"]["action"] == memory_remains["action"]


def test_december_model_format_upgrade_reembeds_unchanged_text_before_reusing_cache(tmp_path):
    from dataclasses import replace
    from memory_remains.config import EmbeddingInputFormat

    class Capture(FakeEmbeddingProvider):
        model = "local/EMBEDDINGGEMMA-300m"

        def __init__(self):
            super().__init__()
            self.documents = []
            self.queries = []

        def embed_documents(self, texts):
            self.documents.extend(texts)
            return super().embed_documents(texts)

        def embed_query(self, text):
            self.queries.append(text)
            return super().embed_query(text)

    model = Capture()
    workspace = _workspace(tmp_path)
    config = _config(tmp_path)
    # Seed an actual index with raw document embeddings and persist its older format.
    old = SQLiteMemoryStore(replace(config, embedding_input_format=EmbeddingInputFormat(query="", document="")), model)
    old.reindex(workspace)
    old_text, = model.documents
    meta = old.read_index_meta()
    old_key = "original-raw-embedding-space"
    with old.connect() as db:
        db.execute("UPDATE memory_index_meta SET value=? WHERE key=?", (json.dumps({
            **meta, "providerKey": old_key, "embeddingInputFormatVersion": 0,
        }), MEMORY_INDEX_META_KEY))
        db.execute("UPDATE memory_embedding_cache SET provider_key=?", (old_key,))

    store = SQLiteMemoryStore(config, model)
    assert store.index_identity()["versionOrder"] == "older"
    assert store.search("glacier")[0].path == "MEMORY.md"
    assert model.queries == []
    store.reindex(workspace)
    new_meta = store.read_index_meta()
    assert new_meta["embeddingInputFormatVersion"] == 1
    assert new_meta["providerKey"] != old_key
    assert model.documents == [old_text, "title: none | text: " + old_text]
    assert store.search("glacier")
    assert model.queries == ["task: search result | query: glacier"]

    explicit = replace(config, embedding_input_format=EmbeddingInputFormat(query="", document=""))
    store = SQLiteMemoryStore(explicit, model)
    assert store.index_identity()["code"] == "provider_settings"
    store.reindex(workspace)
    assert model.documents[-1] == old_text
    assert store.read_index_meta()["providerKey"] not in {old_key, new_meta["providerKey"]}
    assert store.search("glacier")
    assert model.queries[-1] == "glacier"

    # Changing a query instruction affects future queries, never the persisted document space.
    reopened = SQLiteMemoryStore(replace(explicit, embedding_query_instruction="find: "), model)
    assert reopened.index_identity() == {"status": "valid"}
    reopened.reindex(workspace)
    assert len(model.documents) == 3
    assert reopened.search("glacier")
    assert model.queries[-1] == "find: glacier"


def test_december_identity_keeps_only_compatible_lexical_rows_during_format_upgrade(tmp_path):
    from dataclasses import replace

    model = FakeEmbeddingProvider()
    model.model = "nvidia/nemotron-3.5-embed-large"
    store = SQLiteMemoryStore(replace(_config(tmp_path)), model)
    store.reindex(_workspace(tmp_path))
    stored = store.read_index_meta()
    assert stored["embeddingInputFormatVersion"] == 1

    def publish_fragment(**values):
        with store.connect() as db:
            db.execute("UPDATE memory_index_meta SET value=? WHERE key=?",
                       (json.dumps({**stored, **values}), MEMORY_INDEX_META_KEY))

    publish_fragment(embeddingInputFormatVersion=0)
    assert store.index_identity() == {
        "status": "mismatched", "reason": "index embedding input format changed",
        "code": "embedding_input_format", "owner": "openclaw", "versionOrder": "older",
        "lexicalCompatible": True,
    }
    assert store.search("glacier")
    publish_fragment(embeddingInputFormatVersion=0, scopeHash="different scope")
    assert "lexicalCompatible" not in store.index_identity()
    assert store.search("glacier") == []

    publish_fragment(embeddingInputFormatVersion=2, chunkingVersion=5)
    identity = store.index_identity()
    assert (identity["code"], identity["versionOrder"]) == ("embedding_input_format", "newer")
    assert store.search("glacier") == []
