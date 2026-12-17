"""Capture a real SDK compaction summary request without contacting a model."""
import asyncio
from dataclasses import fields
import json
from pathlib import Path
import sys

from memory_remains import FeatureFlags, MemoryConfig
from memory_remains.compaction_replay import ReplayModel
from memory_remains.host import (
    HostSessionRunner, ProviderTurnExecutor, RuntimePromptInput, SessionState,
)
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.turn_tool_dispatch import TurnTool


async def observe_sdk(root, fixture, mode, case):
    catalog = MemorySessionCatalog(root / (mode + ".sqlite"))
    key = "agent:main:" + mode
    catalog.upsert_session(key, {"sessionId": mode, "updatedAt": 1})
    for i, record in enumerate(case["history"]):
        message = fixture["records"][record]
        catalog.append_message(mode, message, session_key=key, event_id=f"prior-{i}",
                               now_ms=message["timestamp"])

    executions = []

    def register(name):
        def execute(_id, _arguments):
            executions.append(name)
            if name in case["refused"]:
                raise PermissionError("Unavailable on this turn")
            return {"content": [{"type": "text", "text": "New lookup"}]}

        return TurnTool(name, execute, execution_allowed=name not in case["refused"], definition={
            "name": name, "description": "", "parameters": fixture["parameters"],
        })

    workspace = root / mode
    model = ReplayModel(**fixture["model"])
    runner = HostSessionRunner.open(
        workspace, catalog=catalog, session=SessionState.new(session_key=key, session_id=mode),
        config=MemoryConfig(workspace_dir=workspace, flags=FeatureFlags(vector_search=False)),
        extra_tools=[register(name) for name in fixture["tools"]], seed_bootstrap=False,
    )
    offers, summaries = [], []

    async def provider(request):
        offers.append(sorted(tool["name"] for tool in request["tools"]))
        if len(offers) == 1:
            raise RuntimeError("maximum context length exceeded")
        return {"role": "assistant", "provider": model.provider, "api": model.api, "model": model.id,
                "stopReason": "stop", "timestamp": 10, "content": [{"type": "text", "text": "Done."}]}

    async def summarize(request):
        summaries.append(request)
        return "Meeting details reviewed."

    outcome = await runner.run_turn(
        fixture["foreground"], request_id="summarize", execute=ProviderTurnExecutor(
            model, 32_000, provider, summarize, keep_recent_tokens=1),
        prompt_context=RuntimePromptInput(offered_tool_names=fixture["tools"]),
    )
    saved = catalog.read_continuation(mode, session_key=key)
    checkpoints = [entry for entry in saved["visibleEvents"] if entry["type"] == "compaction"]
    transcript = catalog.read_transcript(mode, session_key=key)
    if any(row.get("message", {}).get("details", {}).get("openclawSyntheticMissingToolResult")
           for row in transcript.events):
        raise RuntimeError("A synthetic compaction receipt was saved in the source transcript")
    if (len(outcome.failures) == 1 and len(offers) == 1 and not summaries and not checkpoints
            and outcome.failures[0].message.startswith("invalid_replay_transcript:")):
        return {"foregroundDefinitions": offers[0], "summaryRequestFields": [], "messages": None,
                "outcome": "rejected", "reason": outcome.failures[0].message, "executions": executions}
    if outcome.failures or len(offers) != 2 or len(summaries) != 1 or len(checkpoints) != 1:
        raise RuntimeError(f"Expected one saved compaction and retry: {outcome.failures}, "
                           f"{len(offers)} attempts, {len(summaries)} summaries, {len(checkpoints)} checkpoints")
    [summary] = summaries
    return {"foregroundDefinitions": offers[0], "summaryRequestFields": [f.name for f in fields(summary)],
            "messages": summary.messages, "outcome": "compacted", "executions": executions}


async def main(directory, fixture_path):
    fixture = json.loads(fixture_path.read_text())
    for mode, case in fixture["cases"].items():
        result = await observe_sdk(directory, fixture, mode, case)
        (directory / (mode + ".json")).write_text(json.dumps(result))


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
