from __future__ import annotations


import asyncio


import hashlib


import json


import os


from pathlib import Path


import sys


from equivalence.automation_job_state import wire


from equivalence.compaction_active_history import source_text


from memory_remains.compaction_replay import ReplayModel


from memory_remains.config import MemoryConfig


from memory_remains.flags import FeatureFlags


from memory_remains.host import HistoryReplayContext, HostModelResult, HostSessionRunner, RuntimePromptInput, SessionState


from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY


from memory_remains.session_catalog import MemorySessionCatalog


def digest(data):
    return hashlib.sha256(data).hexdigest()


def assistant(model, timestamp, response_id, stop):
    return {"role": "assistant", "content": [], "api": model.api, "provider": model.provider,
            "model": model.id, "responseId": response_id, "timestamp": timestamp, "stopReason": stop,
            "usage": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 0,
                      "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0}}}


def complete_text(message, item):
    for part in item["content"]:
        if part["type"] != "output_text":
            raise ValueError("A text provider reply was required")
        message["content"].append({"type": "text", "text": part["text"],
            "textSignature": json.dumps({"v": 1, "id": item["id"]}, separators=(",", ":"))})


async def drive(case, directory, phase):
    value = case["input"]
    facts = value["model"]
    model = ReplayModel(facts["provider"], facts["api"], facts["id"] if phase == "seed" else value["attemptModelId"],
                        facts["baseUrl"], tuple(facts["input"]), facts["reasoning"])
    clock = value["seedMs" if phase == "seed" else "attemptMs"]
    workspace = directory / "workspace"
    db_path = directory / "catalog.sqlite"
    if phase == "seed":
        workspace.mkdir()
        (workspace / value["file"]["path"]).write_text(source_text(value), encoding="utf8")
    elif not db_path.is_file():
        raise ValueError("The reopened SDK session must already exist")
    catalog = MemorySessionCatalog(db_path, clock_ms=lambda: clock)
    config = MemoryConfig(workspace_dir=workspace, store_path=directory / "index.sqlite",
        flags=FeatureFlags(vector_search=False, temporal_decay=False))
    runner = HostSessionRunner.open(workspace, catalog=catalog, config=config,
        session=SessionState.new(session_key=value["sessionKey"], session_id=value["sessionId"]),
        identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY, seed_bootstrap=False, now_ms=lambda: clock,
        timezone="UTC", time_format="24")
    history = HistoryReplayContext(model, {"channels": {"telegram": {"dmHistoryLimit": value["historyLimit"]}}},
                                  {"accountId": "default", "peerId": "assembly-peer", "chatType": "direct"})
    options = RuntimePromptInput(history_replay=history, offered_tool_names=["memory_get"])
    raw = {"pid": os.getpid(), "ppid": os.getppid(), "phase": phase, "caseSha256": digest(wire(case)),
           "database": str(db_path), "sourceFile": str(Path(__file__).resolve()), "hostCalls": []}
    prompts = value["users"] if phase == "seed" else [value["prompt"]]
    for index, prompt in enumerate(prompts):
        async def execute(turn):
            if phase == "reopen":
                raw["wireInput"] = turn.responses_input()
                raw["stages"] = turn.model_prompt.history_replay.stages
                message = assistant(model, clock, value["attemptResponseId"], "stop")
                complete_text(message, value["replyItem"])
                turn.record_message(message)
            else:
                if index == value["checkpointAfterUser"]:
                    checkpoint = assistant(model, clock, value["seedResponseIds"][0], "stop")
                    tracker = turn.responses_compaction_tracker(checkpoint)
                    item = value["checkpointItem"]
                    tracker.added(item, len(checkpoint["content"]))
                    tracker.completed(item, len(checkpoint["content"]))
                    complete_text(checkpoint, value["checkpointTextItem"])
                    turn.record_message(checkpoint)
                if index == len(prompts) - 1:
                    item = value["callItem"]
                    generated = assistant(model, clock, value["seedResponseIds"][1], "toolUse")
                    call = {"type": "toolCall", "id": item["call_id"] + "|" + item["id"],
                            "name": item["name"], "arguments": json.loads(item["arguments"])}
                    generated["content"].append(call)
                    turn.record_message(generated)
                    raw["tool"] = turn.dispatch(call["id"], call["name"], call["arguments"])
            return HostModelResult()
        outcome = await runner.run_turn(prompt, execute=execute, prompt_context=options,
                                        context_window_tokens=value.get("activeHistory", {}).get("contextTokenBudget"),
                                        request_id=f"assembly-{phase}-{index}")
        if not outcome.ready:
            raise ValueError(f"SDK {phase} failed: {outcome.failures}")
        raw["hostCalls"].append({"request": prompt, "ready": outcome.ready,
            "transcriptCommitted": outcome.transcript_committed, "turnId": outcome.turn_id})
    if phase == "seed" and (active := value.get("activeHistory")):
        events = catalog.read_transcript(value["sessionId"], session_key=value["sessionKey"]).events
        head = next(e["id"] for e in reversed(events) if e.get("id") and e.get("type") == "message")
        kept = next(e["id"] for e in events if e.get("message", {}).get("content") == "Recent turn")
        for label in ("inactive", "recent"):
            catalog.append_message(value["sessionId"], {"role": "user", "content": active[label], "timestamp": clock},
                session_key=value["sessionKey"], event_id="assembly-branch-" + label, parent_id=head, now_ms=clock)
        if active["compact"]:
            catalog.append_events(value["sessionId"], [{"type": "compaction", "id": "assembly-compacted",
                "parentId": "assembly-branch-recent", "timestamp": "2023-09-06T11:33:20.000Z",
                "firstKeptEntryId": kept, "summary": active["summary"], "tokensBefore": 2000}],
                session_key=value["sessionKey"], updated_at_ms=clock)
    return raw


if __name__ == "__main__":
    phase, input_path = sys.argv[1:]
    request = Path(input_path)
    sys.stdout.buffer.write(wire(asyncio.run(drive(json.loads(request.read_bytes()), request.parent, phase))))
