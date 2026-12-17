from __future__ import annotations

from pathlib import Path

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.embeddings import FakeEmbeddingProvider


class SpyEmbeddingProvider:
    provider_id = "spy"
    model = "spy-model"

    def __init__(self):
        self.calls: list[str] = []

    def embed_query(self, text: str) -> list[float]:
        self.calls.append(f"query:{text}")
        return [0.0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(f"documents:{len(texts)}")
        return [[0.0] for _ in texts]


def _seed_workspace(root: Path) -> None:
    (root / "memory").mkdir(parents=True)
    (root / "MEMORY.md").write_text(
        "# MEMORY.md\n\n- Refund policy exception requires supervisor approval.\n",
        encoding="utf-8",
    )
    (root / "memory" / "2026-07-05.md").write_text(
        "## Tool failure\n\nCRM update failed with ERR_CRM_409_CONFLICT.\n",
        encoding="utf-8",
    )


def _fts_only_memory(tmp_path: Path, **flag_overrides) -> Memory:
    _seed_workspace(tmp_path)
    config = MemoryConfig(
        workspace_dir=tmp_path,
        flags=FeatureFlags(
            **{"vector_search": False, "mmr": False, "temporal_decay": False, **flag_overrides}
        ),
    )
    return Memory.from_workspace(tmp_path, config=config)


def test_vector_disabled_never_calls_embedder(tmp_path):
    _seed_workspace(tmp_path)
    spy = SpyEmbeddingProvider()
    config = MemoryConfig(workspace_dir=tmp_path, flags=FeatureFlags(vector_search=False))
    memory = Memory.from_workspace(tmp_path, embedding_provider=spy, config=config)

    memory.search("ERR_CRM_409_CONFLICT")
    memory.store.reindex(memory.workspace)

    assert spy.calls == []


def test_fts_only_works_without_embedding_provider(tmp_path):
    memory = _fts_only_memory(tmp_path)

    result = memory.search("ERR_CRM_409_CONFLICT")

    assert result["provider"] == "none"
    assert "model" not in result
    assert [item["path"] for item in result["results"]] == ["memory/2026-07-05.md"]


def test_fts_only_keyword_hits_keep_full_text_score(tmp_path):
    memory = _fts_only_memory(tmp_path)

    results = memory.search("ERR_CRM_409_CONFLICT")["results"]

    assert results
    for item in results:
        # The raw BM25 score is `textScore`; the ranking score adds the tag's lexical boost
        # (query overlap, path and length), capped at 1, and no text weight scales it.
        assert 1 >= item["score"] >= item["textScore"] > 0
        # Native keyword-only payloads expose the text component only.
        assert "vectorScore" not in item


def test_keyword_ranking_preserves_vowel_signs(tmp_path):
    text = "नदी नद beta"
    (tmp_path / "MEMORY.md").write_text(text, encoding="utf-8")
    config = MemoryConfig(
        workspace_dir=tmp_path, flags=FeatureFlags(vector_search=False, mmr=False, temporal_decay=False),
    )
    memory = Memory.from_workspace(tmp_path, config=config, initialize=False)

    hit, = memory.search("नदी")["results"]
    # December keeps the final vowel sign attached, distinguishing the two words.
    boost = 0.45 + 0.2 / 3 + len(text) / 160
    assert hit["textScore"] > 0
    total = hit["textScore"] + boost
    assert hit["score"] == pytest.approx(total / (1 + boost))


def test_fts_only_relaxes_min_score_when_strict_pass_is_empty(tmp_path):
    memory = _fts_only_memory(tmp_path)

    results = memory.search("ERR_CRM_409_CONFLICT", min_score=0.99)["results"]

    assert [item["path"] for item in results] == ["memory/2026-07-05.md"]


def test_fts_only_search_is_deterministic(tmp_path, monkeypatch):
    monkeypatch.setattr("memory_remains.tools.memory_search.time.time", lambda: 1.0)
    memory = _fts_only_memory(tmp_path)

    first = memory.search("supervisor approval refund exception")
    second = memory.search("supervisor approval refund exception")

    assert first == second


def test_vector_search_enabled_requires_embedding_provider(tmp_path):
    _seed_workspace(tmp_path)

    with pytest.raises(ValueError, match="vector_search is enabled"):
        Memory.from_workspace(tmp_path, config=MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=True)))


def test_missing_embedding_provider_raises_before_creating_any_file(tmp_path):
    workspace = tmp_path / "fresh"

    with pytest.raises(ValueError, match="vector_search is enabled"):
        Memory.from_workspace(workspace, config=MemoryConfig(workspace, flags=FeatureFlags(vector_search=True)))

    assert not workspace.exists()


def test_missing_embedding_provider_leaves_existing_workspace_untouched(tmp_path):
    (tmp_path / "AGENTS.md").write_text("rules\n", encoding="utf-8")

    with pytest.raises(ValueError, match="vector_search is enabled"):
        Memory.from_workspace(tmp_path, config=MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=True)))

    assert sorted(path.name for path in tmp_path.iterdir()) == ["AGENTS.md"]


def test_unsafe_agent_id_raises_before_creating_any_file(tmp_path):
    workspace = tmp_path / "fresh"
    config = MemoryConfig(
        workspace_dir=workspace,
        agent_id="../outside",
        flags=FeatureFlags(vector_search=False),
    )

    with pytest.raises(ValueError, match="agent_id is not filename-safe"):
        Memory.from_workspace(workspace, config=config)

    assert not workspace.exists()


def test_text_search_disabled_uses_vector_only_scores(tmp_path):
    _seed_workspace(tmp_path)
    config = MemoryConfig(
        workspace_dir=tmp_path, flags=FeatureFlags(text_search=False, temporal_decay=False)
    )
    memory = Memory.from_workspace(
        tmp_path,
        embedding_provider=FakeEmbeddingProvider(),
        config=config,
    )

    results = memory.search("supervisor approval")["results"]
    internal = memory.store.search("supervisor approval")

    assert results
    assert len(results) == len(internal)
    for item, candidate in zip(results, internal, strict=True):
        assert item["score"] == candidate.vector_score
        # The raw vector owner retains its ID, while public component scores
        # are present only on hybrid results.
        assert isinstance(item["id"], str)
        assert "vectorScore" not in item and "textScore" not in item


def test_both_search_modes_disabled_is_invalid():
    with pytest.raises(ValueError, match="at least one"):
        FeatureFlags(vector_search=False, text_search=False)


def test_effective_flags_derive_from_legacy_config_fields(tmp_path):
    config = MemoryConfig(
        workspace_dir=tmp_path,
        mmr_enabled=True,
        temporal_decay_enabled=True,
    )

    flags = config.effective_flags()

    assert flags == FeatureFlags(mmr=True, temporal_decay=True)


def test_explicit_flags_override_legacy_config_fields(tmp_path):
    config = MemoryConfig(
        workspace_dir=tmp_path,
        mmr_enabled=True,
        temporal_decay_enabled=True,
        flags=FeatureFlags(mmr=False, temporal_decay=False),
    )

    assert config.effective_flags() == FeatureFlags(mmr=False, temporal_decay=False)


def test_temporal_decay_disabled_leaves_fts_only_scores_untouched(tmp_path):
    _seed_workspace(tmp_path)
    (tmp_path / "memory" / "2020-01-01.md").write_text(
        "Old note about ERR_CRM_409_CONFLICT retries.\n",
        encoding="utf-8",
    )

    def _score(flags: FeatureFlags) -> float:
        config = MemoryConfig(workspace_dir=tmp_path, flags=flags)
        memory = Memory.from_workspace(tmp_path, config=config)
        results = memory.search("ERR_CRM_409_CONFLICT")["results"]
        return next(
            item["score"] for item in results if item["path"] == "memory/2020-01-01.md"
        )

    plain = _score(FeatureFlags(vector_search=False))
    decayed = _score(FeatureFlags(vector_search=False, temporal_decay=True))

    assert decayed < plain


def test_missing_optional_provider_preserves_vectors_and_refuses_stale_or_foreign_reads(tmp_path):
    from memory_remains.index.sqlite_store import MemoryIndexRequiresFullReindexError

    owner = tmp_path / "owner"
    _seed_workspace(owner)
    index = tmp_path / "shared.sqlite"
    config = MemoryConfig(owner, store_path=index)
    memory = Memory.from_workspace(owner, config=config, embedding_provider=FakeEmbeddingProvider(), initialize=False)
    original = memory.store.read_published_index()

    def reopen(root, agent="main"):
        return Memory.from_workspace(
            root, config=MemoryConfig(root, agent_id=agent, store_path=index), initialize=False,
        )

    local = reopen(owner)
    assert [r["path"] for r in local.search("supervisor approval")["results"]] == ["MEMORY.md"]
    for root, agent in ((owner, "other"), (tmp_path / "other-owner", "main")):
        foreign = reopen(root, agent)
        assert not foreign.store.search("supervisor approval")
        with pytest.raises(MemoryIndexRequiresFullReindexError):
            foreign.store.reindex_sources(foreign.workspace, sources=["memory"])
    (owner / "MEMORY.md").unlink()
    assert not reopen(owner).store.search("supervisor approval")
    with pytest.raises(MemoryIndexRequiresFullReindexError):
        local.store.reindex(local.workspace)
    assert not local.store.search("supervisor approval")
    assert original == memory.store.read_published_index()
    memory.store.reindex(memory.workspace)
    assert not reopen(owner).store.search("supervisor approval")
