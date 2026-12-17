"""Compare scores, ordering, and public rows at the shared ranking boundary."""

import json

from memory_remains.index.hybrid import (
    HybridKeywordResult,
    HybridVectorResult,
    merge_hybrid_results,
    select_hybrid_search_results,
)
from memory_remains.index.temporal_decay import TemporalDecayConfig


def candidate(path, snippet, line=1, **fields):
    return dict(
        id=path,
        path=path,
        snippet=snippet,
        startLine=line,
        endLine=line + 1,
        source="sessions" if path.startswith("sessions/") else "memory",
        **fields,
    )


def sdk_fields(row):
    names = {
        "startLine": "start_line",
        "endLine": "end_line",
        "vectorScore": "vector_score",
        "textScore": "text_score",
        "projectKey": "project_key",
        "exactPathSpecificity": "exact_path_specificity",
    }
    return {names.get(k, k): v for k, v in row.items()}


def test_rank_and_select_on_shared_candidates(tmp_path, run_openclaw_probe):
    rows = [
        candidate("memory/2026-11-12.md", "café delivery policy", importance=0.9),
        candidate("memory/2026-12-12.md", "Cafe\u0301 delivery policy", projectKey="atlas"),
        candidate("MEMORY.md", "東京 calendar", line=7),
        candidate("sessions/main/one.jsonl", "delivery dates", line=3),
        candidate("memory/alias.md", "no matching term", exactPathSpecificity=3),
        candidate(
            "memory/unusable.md", "invalid annotation", projectKey="!invalid-project-annotation"
        ),
    ]
    vector_rows = [
        dict(rows[i], vectorScore=s) for i, s in [(0, 0.9), (1, 0.88), (2, 0.73), (3, 0.86), (5, 1)]
    ]
    keyword_rows = [
        dict(rows[i], textScore=s) for i, s in [(0, 0.9), (1, 0.8), (2, 0.4), (4, 0), (5, 1)]
    ]
    vector = [HybridVectorResult(**sdk_fields(r)) for r in vector_rows]
    keyword = [HybridKeywordResult(**sdk_fields(r)) for r in keyword_rows]
    now = 1_797_033_600_000
    mtimes = {rows[3]["path"]: now - 14 * 86_400_000}
    default = {
        "vectorWeight": 0.7,
        "textWeight": 0.3,
        "projects": [],
        "decay": {"enabled": False, "halfLifeDays": 30},
        "mmr": {"enabled": False, "lambda": 0.7},
        "minScore": 0.35,
        "limit": 4,
    }
    cases = [
        {"name": name, **default, **changes}
        for name, changes in [
            ("baseline", {}),
            ("current-project", {"projects": ["atlas"]}),
            ("unrelated", {"projects": ["sable"]}),
            ("dated-and-session-decay", {"decay": {"enabled": True, "halfLifeDays": 7}}),
            ("max-diversity", {"mmr": {"enabled": True, "lambda": 0}}),
            (
                "weighted-diversity",
                {"mmr": {"enabled": True, "lambda": 0.45}, "projects": ["atlas"]},
            ),
            ("only-keywords", {"vectorWeight": 0, "textWeight": 1}),
            ("lexical-fallback", {"minScore": 1.5, "limit": 3}),
        ]
    ]
    sdk = {}
    for case in cases:
        merged = merge_hybrid_results(
            vector=vector,
            keyword=keyword,
            vector_weight=case["vectorWeight"],
            text_weight=case["textWeight"],
            active_project_keys=case["projects"],
            session_source_mtimes=mtimes,
            now_ms=now,
            temporal_decay=TemporalDecayConfig(
                case["decay"]["enabled"], case["decay"]["halfLifeDays"]
            ),
            mmr_enabled=case["mmr"]["enabled"],
            mmr_lambda=case["mmr"]["lambda"],
        )
        selected = select_hybrid_search_results(
            merged=merged,
            keyword=keyword,
            vector_candidates=vector,
            max_results=case["limit"],
            min_score=case["minScore"],
        )
        sdk[case["name"]] = {
            "merged": [r.to_payload() for r in merged],
            "selected": [r.to_payload() for r in selected],
        }
    assert sdk["baseline"] != sdk["max-diversity"] and sdk["baseline"] != sdk["current-project"]
    assert sdk["baseline"] != sdk["dated-and-session-decay"]
    assert all(r["path"] != rows[5]["path"] for r in sdk["baseline"]["merged"])
    assert all("eligibilityScore" not in r for r in sdk["lexical-fallback"]["selected"])
    (tmp_path / "cases.json").write_text(
        json.dumps(
            dict(vector=vector_rows, keyword=keyword_rows, cases=cases, mtimes=mtimes, now=now)
        )
    )
    run_openclaw_probe(
        tmp_path,
        "extensions/memory-core/src/memory",
        "openclaw_hybrid_ranking.probe.ts",
        RANKING_CASE_DIR=str(tmp_path),
    )
    native = json.loads((tmp_path / "observations.json").read_bytes())
    for case in cases:
        key = case["name"]
        assert sdk[key] == native[key], key
