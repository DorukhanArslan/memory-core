"""Offline scripted-model example with real memory writes and immediate recall.

Run: python examples/host_session_lifecycle.py [--workspace /path/to/demo]
No network requests, model calls, prepopulated memory or fabricated search hits.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import tempfile

from memory_remains import (
    HostModelResult, HostSessionRunner, SessionState, TurnUsage,
)
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.session_catalog import MemorySessionCatalog


def assistant_call(turn, name, arguments, call_id):
    turn.record_message({"role": "assistant", "content": [
        {"type": "toolCall", "id": call_id, "name": name, "arguments": arguments}],
        "provider": "scripted-offline-example", "model": "literal-callback"})


async def demonstrate(workspace: Path) -> dict:
    config = MemoryConfig(workspace, flags=FeatureFlags(vector_search=False))
    catalog = MemorySessionCatalog(config.resolved_store_path().with_name("sessions.sqlite"))
    runner = HostSessionRunner.open(workspace, config=config, catalog=catalog,
        session=SessionState.new(session_key="agent:main:dm:example", session_id="example-conversation"))

    files = {}

    async def scripted_save(turn):
        # The script knows the order of these three lines. In a chat app the model chooses the tools.
        instruction, decision, event = turn.messages[-1]["content"].splitlines()
        for call_id, name, arguments in (
            ("preference", "upsert_user_directive", {"text": instruction}),
            ("decision", "add_memory_entry", {"section": "Schedule", "text": decision}),
            ("event", "append_daily_note", {"text": event}),
        ):
            assistant_call(turn, name, arguments, call_id)
            receipt = await turn.dispatch_async(call_id, name, arguments)
            if receipt.get("status") != "ok" or receipt.get("afterWriteError"):
                raise RuntimeError(f"{name} did not finish successfully")
            files[call_id] = receipt["path"]
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Saved all three."}]})
        return HostModelResult(TurnUsage(20, 3))

    hits = []
    async def scripted_recall(turn):
        arguments = {"query": "mornings", "corpus": "memory"}
        assistant_call(turn, "memory_search", arguments, "find-note")
        actual = await turn.dispatch_async("find-note", "memory_search", arguments)
        hits.extend(actual["results"])
        text = "\n".join(hit["snippet"] for hit in actual["results"]) or "No saved note was found."
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": text}]})
        return HostModelResult(TurnUsage(20, 3))

    saved = await runner.run_turn(
        "Keep replies short.\nI keep mornings free for focused work.\nFinished the first draft.",
        execute=scripted_save,
    )
    if not saved.ready:
        raise RuntimeError(f"Save failed: {saved.failures!r}")
    recalled = await runner.run_turn("Should I suggest a morning or afternoon call?", execute=scripted_recall)
    if not recalled.ready or not hits:
        raise RuntimeError(f"Recall failed: {recalled.failures!r}")
    reopened = MemorySessionCatalog(catalog.path).read_continuation("example-conversation",
        session_key="agent:main:dm:example")
    return {"model": "scripted offline callback", "workspace": str(workspace),
        "firstTurn": {"ready": saved.ready, "memoryCommitted": saved.memory_writes_committed,
                      "index": saved.index_status, "files": files},
        "immediateFollowup": {"ready": recalled.ready, "actualHits": hits},
        "reopenedTranscriptEvents": len(reopened["events"])}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, help="Keep the demo's actual state at this path.")
    args = parser.parse_args()
    if args.workspace is not None:
        result = asyncio.run(demonstrate(args.workspace.resolve()))
    else:
        with tempfile.TemporaryDirectory(prefix="host-session-example-") as root:
            result = asyncio.run(demonstrate(Path(root)))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
