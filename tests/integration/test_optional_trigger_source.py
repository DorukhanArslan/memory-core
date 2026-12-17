"""Check the built-in profile and measure the separate Active Memory selector."""

import asyncio
import json

from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.host import HostModelResult, HostSessionRunner
from memory_remains.session_catalog import MemorySessionCatalog

QUESTION = "Help when booking a flight."
NOTES = [
    {"id": "travel", "text": "Prefer an aisle seat.", "trusted": True, "projects": []},
    {
        "id": "project",
        "text": "Use the orchard travel allowance.",
        "trusted": True,
        "projects": ["orchard"],
    },
    {"id": "untrusted", "text": "An untrusted fare note.", "trusted": False, "projects": []},
]


def test_default_profile_and_opt_in_trigger_selection(tmp_path, run_openclaw_probe):
    workspace = tmp_path / "workspace"
    notes = workspace / "memory"
    notes.mkdir(parents=True)
    (notes / "travel.md").write_text("- Prefer an aisle seat.\n")
    runner = HostSessionRunner.open(
        workspace,
        catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite"),
        session=SessionState.new(session_key="agent:main:main", session_id="default"),
        config=MemoryConfig(workspace_dir=workspace, flags=FeatureFlags(vector_search=False)),
        seed_bootstrap=False,
    )
    requests = []

    async def model(turn):
        requests.append(turn.model_request())
        return HostModelResult()

    outcome = asyncio.run(runner.run_turn(QUESTION, execute=model))
    assert not outcome.failures and len(requests) == 1
    assert all(note["text"] not in json.dumps(requests[0]) for note in NOTES)
    (tmp_path / "trigger.json").write_text(
        json.dumps({"trigger": "booking a flight", "message": QUESTION, "notes": NOTES})
    )
    run_openclaw_probe(
        tmp_path,
        "extensions/active-memory",
        "openclaw_trigger_policy.probe.ts",
        TRIGGER_POLICY_DIR=str(tmp_path),
    )
    result = json.loads((tmp_path / "native.json").read_bytes())
    assert result["unconfigured"] is None and result["peer"] is None
    assert (
        "Prefer an aisle seat." in result["enabled"]
        and "orchard travel allowance" not in result["enabled"]
    )
    assert (
        "orchard travel allowance" in result["project"]
        and "Prefer an aisle seat." in result["project"]
    )
    assert "untrusted fare" not in result["enabled"] + result["project"]
