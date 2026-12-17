"""Compare the recipient of an interrupted turn with periodic scheduling disabled."""

import asyncio
import json

from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.host import HostModelResult, HostSessionRunner
from memory_remains.session_catalog import MemorySessionCatalog

SESSIONS = [
    {"key": "agent:main:dashboard:original", "id": "original", "interrupted": True},
    {"key": "agent:main:main", "id": "parent", "interrupted": False},
    {"key": "agent:main:dashboard:recent", "id": "recent", "interrupted": False},
]


async def sdk_recipients(root):
    workspace = root / "workspace"
    database = root / "sessions.sqlite"
    config = MemoryConfig(workspace_dir=workspace, flags=FeatureFlags(vector_search=False))

    def open_runner(row):
        return HostSessionRunner.open(
            workspace,
            catalog=MemorySessionCatalog(database),
            config=config,
            session=SessionState.new(session_key=row["key"], session_id=row["id"]),
            seed_bootstrap=False,
        )

    catalog = MemorySessionCatalog(database)
    for i, row in enumerate(SESSIONS):
        catalog.upsert_session(row["key"], {"sessionId": row["id"], "updatedAt": 100 + i})
    recipients = []

    async def execute(turn):
        recipients.append(turn.session.session_key)
        turn.record_message(
            {"role": "assistant", "content": [{"type": "text", "text": "Work resumed."}]}
        )
        return HostModelResult()

    original, parent, recent = SESSIONS
    incoming = {
        "role": "user",
        "content": "Resume the interrupted work.",
        "provenance": {"kind": "internal_system", "sourceTool": "restart"},
    }
    # The host supplies the identity captured before restart. The runner owns admission and deduplication.
    outcome = await open_runner(original).run_turn(
        incoming, execute=execute, request_id="restart-original"
    )
    assert not outcome.failures
    first = list(recipients)
    await open_runner(original).run_turn(incoming, execute=execute, request_id="restart-original")
    for row in (parent, recent):
        assert "Work resumed." not in json.dumps(
            MemorySessionCatalog(database).read_continuation(row["id"], session_key=row["key"])[
                "context"
            ]["messages"]
        )
    return {"first": first, "afterRestart": recipients}


def test_restart_admits_only_the_original_recipient(tmp_path, run_openclaw_probe):
    expected = {"first": [SESSIONS[0]["key"]], "afterRestart": [SESSIONS[0]["key"]]}
    assert asyncio.run(sdk_recipients(tmp_path)) == expected
    (tmp_path / "sessions.json").write_text(json.dumps(SESSIONS))
    run_openclaw_probe(
        tmp_path,
        "src/gateway",
        "openclaw_restart_recipient.probe.ts",
        RESTART_RECIPIENT_DIR=str(tmp_path),
    )
    assert json.loads((tmp_path / "owner.json").read_bytes()) == expected
    assert json.loads((tmp_path / "unprivileged.json").read_bytes()) == {
        "first": [],
        "afterRestart": [],
    }


def test_restart_cannot_recreate_a_removed_session(tmp_path):
    root = tmp_path / "workspace"
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite")
    target = SESSIONS[0]
    runner = HostSessionRunner.open(
        root,
        catalog=catalog,
        session=SessionState.new(session_key=target["key"], session_id=target["id"]),
        config=MemoryConfig(workspace_dir=root, flags=FeatureFlags(vector_search=False)),
        seed_bootstrap=False,
    )
    catalog.upsert_session(target["key"], {"sessionId": target["id"]})
    catalog.remove_session(target["key"])
    calls = []

    async def model(turn):
        calls.append(turn)
        return HostModelResult()

    result = asyncio.run(
        runner.run_turn(
            {
                "role": "user",
                "content": "Resume.",
                "provenance": {"kind": "internal_system", "sourceTool": "restart"},
            },
            request_id="late",
            execute=model,
        )
    )
    assert not calls and len(result.failures) == 1
    assert "original session" in result.failures[0].message
    assert catalog.get_session_entry(target["key"]) is None
