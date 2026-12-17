"""Observe tool text at the host's provider callback and in the reopened catalog."""

import asyncio
import json
from pathlib import Path
import sys

from memory_remains import FeatureFlags, MemoryConfig, secret_registry
from memory_remains.compaction_replay import ReplayModel
from memory_remains.host import (
    HistoryReplayContext,
    HostSessionRunner,
    ProviderTurnExecutor,
    RuntimePromptInput,
    SessionState,
)
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.turn_tool_dispatch import TurnTool


def observation(messages, secret):
    # Some transports rewrite call IDs. Match the result to the call seen on this boundary.
    ids = {
        block["id"]
        for msg in messages
        if msg.get("role") == "assistant"
        for block in msg["content"]
        if block.get("type") == "toolCall" and block["name"] == "lookup"
    }
    return {
        "content": [
            msg["content"]
            for msg in messages
            if msg.get("role") == "toolResult"
            and msg["toolName"] == "lookup"
            and msg["toolCallId"] in ids
        ],
        "rawValuePresent": secret in json.dumps(messages, ensure_ascii=False),
    }


async def run_case(root, phase, case, model, fixture):
    writing = phase == "write"
    calls = []
    requests = []
    secret = fixture["secret"]
    workspace = root / case
    key = "agent:main:" + case.lower()
    catalog = MemorySessionCatalog(workspace / "catalog.sqlite")
    result = {}

    def lookup(call_id, _args):
        calls.append(call_id)
        return {"content": [{"type": "text", "text": fixture["text"]}]}

    tool = TurnTool(
        "lookup",
        lookup,
        definition={
            "name": "lookup",
            "description": "Read the sample note.",
            "parameters": {"type": "object", "properties": {}},
        },
    )
    runner = HostSessionRunner.open(
        workspace,
        catalog=catalog,
        session=SessionState.new(session_key=key, session_id=case),
        config=MemoryConfig(workspace_dir=workspace, flags=FeatureFlags(vector_search=False)),
        extra_tools=[tool],
        seed_bootstrap=False,
    )
    if not writing:
        snapshot = catalog.read_transcript(case, session_key=key)
        result["history"] = observation(
            [e["message"] for e in snapshot.events if e["type"] == "message"], secret
        )

    async def provider(request):
        requests.append(observation(request["messages"], secret))
        first = writing and len(requests) == 1
        content = (
            [{"type": "toolCall", "id": "calllookup", "name": "lookup", "arguments": {}}]
            if first
            else [{"type": "text", "text": "Done."}]
        )
        return {
            "role": "assistant",
            "provider": model.provider,
            "api": model.api,
            "model": model.id,
            "stopReason": "toolUse" if first else "stop",
            "timestamp": 1000,
            "content": content,
        }

    async def summarize(_request):
        raise AssertionError("Unexpected compaction")

    # The SDK offers an additional replay policy for its two OpenAI-compatible APIs.
    replay = (
        HistoryReplayContext(model)
        if model.api in {"openai-responses", "openai-completions"}
        else None
    )
    outcome = await runner.run_turn(
        "Read the sample note." if writing else "Continue.",
        request_id=phase,
        execute=ProviderTurnExecutor(model, 64_000, provider, summarize),
        prompt_context=RuntimePromptInput(offered_tool_names=["lookup"], history_replay=replay),
    )
    if (
        outcome.failures
        or calls != (["calllookup"] if writing else [])
        or len(requests) != (2 if writing else 1)
    ):
        raise RuntimeError(
            f"Unexpected {case} {phase} turn: {outcome.failures}, {calls}, {len(requests)} requests"
        )
    result["live" if writing else "replay"] = requests[-1]
    return result


async def main(phase, directory, fixture_path):
    fixture = json.loads(Path(fixture_path).read_text())
    if phase == "write":
        secret_registry.register_secret_value_for_redaction(fixture["secret"])
    else:
        assert not secret_registry.is_secret_value_registered_for_redaction(fixture["secret"])
    root = Path(directory)
    rows = {
        case: await run_case(root, phase, case, ReplayModel(**route), fixture)
        for case, route in fixture["routes"].items()
    }
    (root / f"redaction-{phase}.json").write_text(json.dumps(rows))


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
