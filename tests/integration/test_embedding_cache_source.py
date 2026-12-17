"""Check actual provider calls and committed vectors across cache and model changes."""

import json

import httpx

from memory_remains import Memory, MemoryConfig
from memory_remains.embeddings.openai_compatible import OpenAICompatibleEmbeddingProvider
from memory_remains.index.embedding_cache import decode_memory_embedding, encode_memory_embedding


def test_embedding_reuse_and_dimension_repair(tmp_path, monkeypatch, run_openclaw_probe):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Alpha memory.\n")
    steps = [
        {"model": model, "wrongSize": wrong}
        for model, wrong in [
            ("fixture-a", False),
            ("fixture-a", False),
            ("fixture-a", True),
            ("fixture-b", False),
            ("fixture-b", False),
        ]
    ]
    (tmp_path / "steps.json").write_text(json.dumps(steps))
    run_openclaw_probe(
        tmp_path,
        "extensions/memory-core/src/memory",
        "openclaw_embedding_cache.probe.ts",
        EMBEDDING_CASE_DIR=str(tmp_path),
    )
    native = json.loads((tmp_path / "observed.json").read_bytes())
    requests = []

    def post(url, *, json, **_):
        assert url == "https://embedding.invalid/v1/embeddings"
        assert json["dimensions"] == 3
        requests.append(json["model"])
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "data": [{"index": i, "embedding": [1, 0, 0]} for i, _ in enumerate(json["input"])]
            },
        )

    monkeypatch.setattr(httpx, "post", post)
    sdk = []
    for step in steps:
        config = MemoryConfig(root)
        provider = OpenAICompatibleEmbeddingProvider(
            api_key="fixture",
            model=step["model"],
            base_url="https://embedding.invalid/v1",
            output_dimensions=3,
        )
        mem = Memory.from_workspace(
            root, config=config, embedding_provider=provider, initialize=False, reindex=False
        )
        if step["wrongSize"]:
            with mem.store.connect() as db:
                updated = db.execute(
                    "UPDATE memory_embedding_cache SET dims=4, embedding=? WHERE model=?",
                    (encode_memory_embedding([1, 0, 0, 0]), step["model"]),
                )
                assert updated.rowcount == 1
        mem.store.reindex(mem.workspace, force=True)
        with mem.store.connect() as db:
            dims, raw = db.execute(
                "SELECT dims,embedding FROM memory_embedding_cache WHERE model=?", (step["model"],)
            ).fetchone()
            paths = [r[0] for r in db.execute("SELECT path FROM chunks ORDER BY path")]
            sdk.append(
                {
                    "calls": len(requests),
                    "dims": dims,
                    "vector": decode_memory_embedding(raw),
                    "paths": paths,
                }
            )
    assert [s["calls"] for s in native] == [1, 1, 2, 3, 3]
    assert sdk == native
