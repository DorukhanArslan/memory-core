"""Compare refused and completed tool history delivered to each route's compactor."""

import asyncio
import json

import pytest

from equivalence.targets.current.compaction_tools import observe_sdk
from equivalence.targets.current.compare import HERE, REDACTION_FIXTURE, TOOL_FIXTURE, _tool_records


@pytest.mark.parametrize("provider", ["openai", "openrouter", "anthropic", "google"])
def test_compaction_tool_history_across_provider_routes(tmp_path, provider, run_openclaw_probe):
    routes = json.loads(REDACTION_FIXTURE.read_bytes())["routes"]
    model = next(route for route in routes.values() if route["provider"] == provider)
    fixture = json.loads(TOOL_FIXTURE.read_bytes())
    fixture["baseUrl"] = {
        "openai": "https://api.openai.com/v1",
        "openrouter": "https://openrouter.ai/api/v1",
        "anthropic": "https://api.anthropic.com",
        "google": "https://generativelanguage.googleapis.com/v1beta",
    }[provider]
    fixture["model"] = model
    fixture["records"]["calls"].update(provider=provider, api=model["api"], model=model["id"])
    fixture_path = tmp_path / "fixture.json"
    fixture_path.write_text(json.dumps(fixture))
    run_openclaw_probe(
        tmp_path, "src/agents/embedded-agent-runner", HERE / "compaction-tools.probe.ts",
        COMPACTION_FIXTURE=str(fixture_path), COMPACTION_RESULTS=str(tmp_path),
    )
    sdk_root = tmp_path / "sdk"
    sdk_root.mkdir()
    for mode, case in fixture["cases"].items():
        native = json.loads((tmp_path / (mode + ".json")).read_bytes())
        sdk = asyncio.run(observe_sdk(sdk_root, fixture, mode, case))
        assert native["outcome"] == sdk["outcome"], mode
        assert native.get("reason") == sdk.get("reason"), mode
        assert native["executions"] == sdk["executions"] == [], mode
        assert native["replayAllowlist"] == sorted(set(fixture["tools"]) - set(case["refused"])), mode
        if native["outcome"] == "compacted":
            assert _tool_records(sdk["messages"]) == _tool_records(native["messages"]), mode
