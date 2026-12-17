"""Measure whole terms and substrings in real multilingual Markdown indexes."""

import json

from memory_remains import FeatureFlags, Memory, MemoryConfig

NOTES = {
    "chinese": "本周会议安排明天公布",
    "japanese": "東京駅周辺の案内",
    "korean": "다음회의일정입니다",
    "mixed": "Release 手順 complete",
    "control": "Separate control.",
}
QUERIES = [
    *list(NOTES.values())[:3],
    "会议安排",
    "会议",
    "東京駅",
    "東京",
    "회의일정",
    "회의",
    "手順",
    "control",
]


def test_default_multilingual_search_and_optional_trigram(tmp_path, run_openclaw_probe):
    for repo in ("default", "trigram", "sdk"):
        root = tmp_path / repo
        (root / "memory").mkdir(parents=True)
        for name, note in NOTES.items():
            (root / "memory" / (name + ".md")).write_text(note + "\n")
    root = tmp_path / "sdk"
    config = MemoryConfig(
        workspace_dir=root,
        citation_mode="off",
        flags=FeatureFlags(vector_search=False, temporal_decay=False),
    )

    def open_memory():
        return Memory.from_workspace(root, config=config)

    def read(memory):
        return {
            q: [
                [r["path"], r["startLine"], r["endLine"], r["snippet"]]
                for r in memory.search(q, max_results=5, min_score=0)["results"]
            ]
            for q in QUERIES
        }

    memory = open_memory()
    memory.store.reindex(memory.workspace)
    observed = {"first": read(memory), "reopened": read(open_memory())}
    (tmp_path / "queries.json").write_text(json.dumps(QUERIES))
    run_openclaw_probe(
        tmp_path,
        "extensions/memory-core/src/memory",
        "openclaw_cjk_modes.probe.ts",
        CJK_CASE_DIR=str(tmp_path),
    )
    native = json.loads((tmp_path / "native.json").read_bytes())
    assert native["default"] == observed
    assert all(observed["first"][q] for q in QUERIES[:3])
    assert native["trigram"]["first"] == native["trigram"]["reopened"]
    for query in ("会议安排", "会议", "東京駅", "東京", "회의일정", "회의"):
        assert not observed["first"][query]
        assert len(native["trigram"]["first"][query]) == 1
