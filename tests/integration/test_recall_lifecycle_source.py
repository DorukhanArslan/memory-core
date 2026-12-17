"""Compare durable recall, trust, session lineage and forget with the pinned runtime."""

import json
from pathlib import Path

from memory_remains import MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.recall import record_short_term_recalls
from memory_remains.consolidation.store import read_canonical_recall_store, recall_store_path

NOW = 1797076800000
DAY = 86_400_000
NOTE = "memory/2026-12-12.md"
FACT = "The kestrel notebook is stored in the blue cabinet."


def observations():
    def hit(session, origin, path=NOTE, line=3, snippet=FACT):
        return {
            "source": "memory", "path": path, "startLine": line, "endLine": line,
            "snippet": snippet, "score": 0.875, "projectKey": "Example.Org/Release",
            "provenance": {"originClass": origin, "sessionKind": "direct", "observedAt": NOW},
            "sessionOrigin": {"agentId": "main", "sessionId": session, "sessionKey": f"agent:main:{session}"},
        }

    owner = hit("owner", "owner")
    peer = hit("peer", "untrusted")
    other = hit("peer", "agent", line=5, snippet="The team meets at the north pier.")
    excluded = {**owner, "path": "MEMORY.md"}
    cases = [
        {"name": "mixed paths", "query": "where is the notebook", "hits": [owner, excluded]},
        {"name": "same query and day", "query": "where is the notebook", "hits": [owner]},
        {"name": "same query next day", "query": "where is the notebook", "hits": [peer]},
        {"name": "daily claim", "query": "daily scan", "signal": "daily", "hits": [owner]},
        {"name": "grounded backfill", "query": "source lookup", "signal": "grounded",
         "hits": [{**owner, "signalCount": 2, "query": "confirmed notebook", "dayBucket": "2026-12-11"}]},
        {"name": "other source", "query": "team venue", "hits": [other]},
        {"name": "other workspace", "workspace": "other", "query": "where is the notebook", "hits": [other]},
        {"name": "forget owner", "forget": "owner"},
        {"name": "replay forgotten source", "query": "where is the notebook", "hits": [owner]},
        {"name": "repeat forget", "forget": "owner"},
    ]
    for index, case in enumerate(cases):
        case["now"] = NOW + (DAY if index >= 2 else 0) + index
    return cases


def sdk(root, cases):
    workspaces = {key: root / key for key in ("main", "other")}
    for workspace in workspaces.values():
        note = workspace / NOTE
        note.parent.mkdir(parents=True)
        note.write_text(f"# Notes\n\n{FACT}\n\nThe team meets at the north pier.\n", encoding="utf-8")
    events = {key: [] for key in workspaces}
    snapshots = {}
    for case in cases:
        now = case["now"]
        key = case.get("workspace", "main")
        config = MemoryConfig(workspace_dir=workspaces[key], store_path=root / f"{key}.sqlite")
        ledger = MemoryEntryOriginLedger(lambda agent: root / "origins" / f"{agent}.sqlite")
        if "forget" in case:
            forget_memory_entries(config=config, agent_id="main", origins=ledger,
                                  session_ids=[case["forget"]], now_ms=now)
        else:
            record_short_term_recalls(config=config, origins=ledger, now_ms=now, timezone="UTC",
                                      query=case["query"], results=case["hits"], signal_type=case.get("signal", "recall"),
                                      dedupe_by_query_per_day=True, on_event=events[key].append)
        snapshots[case["name"]] = {
            "stores": {k: read_canonical_recall_store(recall_store_path(w), now)["entries"]
                       for k, w in workspaces.items()},
            "events": {k: list(v) for k, v in events.items()},
            "origins": [[o.entry_key, o.agent_id, o.session_id, o.session_key, o.origin_class, o.observed_at]
                        for o in ledger.list("main")],
        }
    return snapshots


def test_recorded_claim_events_trust_and_forgotten_lineage(tmp_path: Path, run_openclaw_probe):
    cases = observations()
    actual = sdk(tmp_path / "sdk", cases)
    first = next(iter(actual["mixed paths"]["stores"]["main"].values()))
    assert (first["path"], first["startLine"], first["endLine"]) == (NOTE, 3, 3)
    assert [e["type"] for e in actual["mixed paths"]["events"]["main"]] == [
        "memory.recall.recorded", "memory.recall.skipped"]
    assert actual["same query and day"]["stores"]["main"][first["key"]]["recallCount"] == 1
    mixed = actual["same query next day"]["stores"]["main"][first["key"]]
    assert mixed["recallCount"] == 2 and mixed["provenance"]["originClass"] == "untrusted"
    entries = actual["grounded backfill"]["stores"]["main"]
    assert entries[first["key"]]["dailyCount"] == 1
    assert sum(entry["groundedCount"] for entry in entries.values()) == 2
    assert len(actual["forget owner"]["stores"]["main"]) == 1
    assert first["key"] not in actual["forget owner"]["stores"]["main"]
    assert actual["forget owner"] == actual["replay forgotten source"] == actual["repeat forget"]
    assert actual["other workspace"]["stores"]["other"] == actual["repeat forget"]["stores"]["other"]

    (tmp_path / "cases.json").write_text(json.dumps({"note": NOTE, "fact": FACT, "cases": cases}))
    run_openclaw_probe(tmp_path, "extensions/memory-core/src", "openclaw_recall_lifecycle.probe.ts",
                       RECALL_CASE_DIR=str(tmp_path), OPENCLAW_STATE_DIR=str(tmp_path / "state"))
    reference = json.loads((tmp_path / "observed.json").read_bytes())
    for name, snapshot in actual.items():
        assert snapshot == reference[name], name
