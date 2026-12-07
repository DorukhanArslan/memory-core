"""Measure persisted workspace behavior through the SDK on the shared fixture."""

from datetime import datetime
import json
import sys
from pathlib import Path
from unittest.mock import patch

from memory_core import FeatureFlags, Memory, MemoryConfig
from memory_core.consolidation.audit import repair_short_term_promotion_artifacts
from memory_core.consolidation.forget import forget_memory_entries, scrub_memory_content
from memory_core.consolidation.origins import MemoryEntryOriginLedger
from memory_core.consolidation.promotion import (
    rank_short_term_promotion_candidates,
    run_short_term_promotion,
)
from memory_core.consolidation.store import recall_store_path
from memory_core.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY
from memory_core.tools.memory_get import memory_get
from memory_core.workspace import list_memory_files


def measure(directory, fixture):
    root = directory / "memory-workspace"
    config = MemoryConfig(
        root,
        store_path=directory / "search.sqlite",
        citation_mode="on",
        flags=FeatureFlags(vector_search=False),
    )
    memory = Memory.from_workspace(root, config=config, initialize=False)
    rows = {
        "fileDiscovery": sorted(
            path.relative_to(root).as_posix() for path in list_memory_files(root)
        )
    }
    excerpt = fixture["excerpt"]
    read = memory_get(
        config, path=excerpt["relPath"], from_line=excerpt["from"], lines=excerpt["lines"]
    )
    rows["excerpt"] = {key: read[key] for key in ("path", "text")}

    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(fixture["nowMs"] / 1000, tz=tz)

    with patch("memory_core.index.temporal_decay.datetime", FixtureClock):
        native_rows = memory.store.search(fixture["query"], max_results=3, min_score=0)
        rows["keywordSearch"] = [
            dict(
                path=r.path,
                startLine=r.start_line,
                endLine=r.end_line,
                snippet=r.snippet,
                score=r.score,
            )
            for r in native_rows
        ]
        hits = memory.search(fixture["query"], max_results=3, min_score=0, corpus="memory")[
            "results"
        ]
        rows["citations"] = [{key: row[key] for key in ("citation", "snippet")} for row in hits]
    scrub = scrub_memory_content(
        content=fixture["scrub"]["content"],
        entry_keys=set(),
        session_ids=set(),
        corpus_snippets=set(fixture["scrub"]["snippets"]),
        agent_id="main",
    )
    rows["forgetContent"] = {
        "content": scrub.content,
        "removedLines": scrub.removed_lines,
        "removedEntries": scrub.removed_entries,
    }
    recall = recall_store_path(root)
    recall.parent.mkdir(parents=True, exist_ok=True)
    recall.write_text(json.dumps(fixture["recall"]), encoding="utf-8")
    now = fixture["nowMs"]
    identity = OPENCLAW_COMPAT_RUNTIME_IDENTITY
    rows["repair"] = [
        repair_short_term_promotion_artifacts(config, now, identity=identity).as_dict()
        for _ in range(2)
    ]
    options = dict(
        config=config, now_ms=now, min_score=0, min_recall_count=0, min_unique_queries=0, limit=3
    )
    candidates = rank_short_term_promotion_candidates(**options)
    rows["promotionRanking"] = [
        {key: c.to_json()[key] for key in ("key", "path", "startLine", "endLine", "score")}
        for c in candidates
    ]
    applied = run_short_term_promotion(
        **options, store=memory.store, timezone="UTC", candidates=candidates, identity=identity
    )
    rows["promotionWrite"] = {
        "appended": applied.appended,
        "reconciledExisting": applied.reconciled_existing,
        "applied": [c.key for c in applied.applied_candidates],
        "content": (root / "MEMORY.md").read_text(encoding="utf-8"),
    }
    note = root / fixture["forget"]["path"]
    note.write_text(fixture["forget"]["content"], encoding="utf-8")
    rows["forgetWorkspace"] = []
    for dry_run in (True, False):
        report = forget_memory_entries(
            config=config,
            agent_id="main",
            session_ids=[fixture["forget"]["sessionId"]],
            origins=MemoryEntryOriginLedger(lambda _: config.resolved_store_path()),
            store=memory.store,
            dry_run=dry_run,
            now_ms=now,
        )
        rows["forgetWorkspace"].append(
            {"report": report.to_json(), "content": note.read_text(encoding="utf-8")}
        )
    return rows


if __name__ == "__main__":
    directory, fixture_file = map(Path, sys.argv[1:])
    observations = measure(directory, json.loads(fixture_file.read_bytes()))
    (directory / "memory-results.json").write_text(json.dumps(observations), encoding="utf-8")
