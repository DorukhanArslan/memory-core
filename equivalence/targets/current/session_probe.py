"""Observe the Python SDK on the same committed transcripts as the OpenClaw runner."""
import asyncio
import json
from pathlib import Path
import sys
from unittest.mock import patch

from memory_core import FeatureFlags, MemoryConfig
from memory_core.compaction_replay import ReplayModel
from memory_core.history_replay import HistoryReplayContext
from memory_core.host import HostModelResult, HostSessionRunner, SessionState
from memory_core.model_prompt import RuntimePromptInput
from memory_core.session_catalog import MemorySessionCatalog
from memory_core.transcript_rewrite import TranscriptSessionManager


def overlap_readers(catalog, name, key):
    # At the transcript SELECT the first SDK reader has entered its transaction.
    # Complete the sibling read (and connection close) before the first SELECT resumes.
    connect = catalog._connect
    siblings = []

    def observed_connection():
        db = connect()

        def trace(sql):
            if "FROM memory_session_events " in sql:
                with patch.object(catalog, "_connect", connect):
                    peer = catalog.read_transcript(name, session_key=key)
                siblings.append([event["id"] for event in peer.events])

        db.set_trace_callback(trace)
        return db

    with patch.object(catalog, "_connect", observed_connection):
        first = catalog.read_transcript(name, session_key=key)
    peer, = siblings
    return {"peer": peer, "afterClose": [event["id"] for event in first.events]}


async def observe_restart(catalog, workspace, session_id, key, fixture):
    runner = HostSessionRunner.open(
        workspace, catalog=catalog, session=SessionState.new(session_key=key, session_id=session_id),
        config=MemoryConfig(workspace_dir=workspace, openclaw_version="v2026.12.4",
                            flags=FeatureFlags(vector_search=False)),
        now_ms=lambda: fixture["now"],
    )
    prior_ids = {row["id"] for row in fixture["sessions"][session_id]}
    observed = []

    async def admitted(turn):
        branch = catalog.read_continuation(session_id, session_key=key)["visibleEvents"]
        observed.append([row["message"]["content"] for row in branch
                         if row["type"] == "message" and row["id"] in prior_ids])
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Resumed."}]})
        return HostModelResult()

    prompt = RuntimePromptInput(history_replay=HistoryReplayContext(
        model=ReplayModel(provider="openai", api="openai-completions", id="offline-model")))
    result = await runner.run_turn(fixture["admissions"][session_id], execute=admitted, prompt_context=prompt,
                                   request_id="restart-followup")
    if result.failures or len(observed) != 1:
        raise RuntimeError(f"Restart admission failed: {result.failures}")
    return observed[0]


def main():
    phase, directory, fixture_file = sys.argv[1:]
    root = Path(directory)
    fixture = json.loads(Path(fixture_file).read_text())
    catalog = MemorySessionCatalog(root / "catalog.sqlite", openclaw_version="v2026.12.4",
                                   clock_ms=lambda: fixture["now"])
    results = {}
    for name, rows in fixture["sessions"].items():
        key = "agent:main:" + name
        if phase == "seed":
            catalog.upsert_session(key, {"sessionId": name, "updatedAt": fixture["now"]})
            header = {"type": "session", "id": name, "version": 4, "timestamp": fixture["timestamp"]}
            catalog.replace_events(name, [header, *({"timestamp": fixture["timestamp"], **r} for r in rows)],
                                   session_key=key)
            continue
        state = catalog.read_continuation(name, session_key=key)
        results[name] = {"events": state["events"], "visible": [r["id"] for r in state["visibleEvents"]],
                         "context": state["context"]}
        if name == "history":
            results["overlappingReads"] = overlap_readers(catalog, name, key)
        if name == "compaction":
            manager = TranscriptSessionManager.from_active_branch(state["visibleEvents"])
            next_checkpoint = fixture["nextCheckpoint"]
            with patch("memory_core.transcript_rewrite._now_iso", return_value=fixture["timestamp"]):
                new_id = manager.append_compaction(next_checkpoint["summary"], next_checkpoint["firstKeptEntryId"],
                                                   next_checkpoint["tokensBefore"])
            catalog.append_events(name, [manager.get_entry(new_id)], session_key=key, expected_version=state["version"])
            saved = catalog.read_continuation(name, session_key=key)
            entry = saved["events"][-1]
            if entry["id"] != new_id:
                raise RuntimeError("New compaction checkpoint was not committed")
            results["compactionAppend"] = {"checkpoint": {**entry, "id": "<new-checkpoint>"}, "context": saved["context"]}
        if name in fixture["admissions"]:
            results[name + "Admission"] = asyncio.run(observe_restart(catalog, root / "workspace", name, key, fixture))
    (root / (phase + ".json")).write_text(json.dumps(results))


if __name__ == "__main__":
    main()
