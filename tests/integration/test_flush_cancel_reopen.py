"""Cancel a due flush at a known write boundary and retry after a process restart."""

import asyncio
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
import os
from pathlib import Path
import shutil

import pytest

from equivalence.harness import _validate_reference
from equivalence.targets.current.compare import PIN, _run_native_suite
from memory_core import FeatureFlags, MemoryConfig, SessionState, TurnUsage
from memory_core.host.lifecycle import HostModelResult, HostSessionRunner
from memory_core.session_catalog import MemorySessionCatalog


CASE = {
    "id": "flush-cancel-reopen",
    "key": "agent:main:main",
    "cycle": 2,
    "prior": {"kind": "failed", "failureCount": 1},
    "user": "Remember the Birch port.",
    "answer": "Birch uses port 8421.",
    "day": "memory/2026-12-10.md",
    "seed": "Operator note.\n\n",
    "line": "- Birch uses port 8421.\n",
}
NOW = 1_796_860_800_000


def _sdk_phase(root, phase):
    f = json.loads((root / "case.json").read_bytes())
    catalog = MemorySessionCatalog(root / "sessions.sqlite", clock_ms=lambda: NOW)
    workspace = root / "workspace"
    if phase == "cancel":
        catalog.upsert_session(f["key"], {
            "sessionId": f["id"], "compactionCount": f["cycle"], "memoryFlush": f["prior"],
        })
    runner = HostSessionRunner.open(
        workspace, catalog=catalog, session=SessionState.new(session_key=f["key"], session_id=f["id"]),
        config=MemoryConfig(workspace_dir=workspace, flags=FeatureFlags(vector_search=False)),
        now_ms=lambda: NOW,
    )

    async def model(turn):
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": f["answer"]}]})
        return HostModelResult(TurnUsage(176_000, 10))

    async def cancel():
        entered = asyncio.Event()
        release = asyncio.Event()

        async def flush(turn):
            assert turn.flush_request.target == f["day"]
            if f["afterWrite"]:
                args = {"path": f["day"], "content": f["line"]}
                turn.record_message({"role": "assistant", "content": [
                    {"type": "toolCall", "id": "save", "name": "write", "arguments": args},
                ]})
                receipt = await turn.dispatch_async("save", "write", args)
                assert receipt["status"] == "ok" and receipt["details"]["changed"]
            entered.set()
            await release.wait()

        task = asyncio.create_task(runner.run_turn(f["user"], execute=model, execute_flush=flush))
        try:
            await asyncio.wait_for(entered.wait(), timeout=10)
            task.cancel()
            await asyncio.sleep(0)
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        outcome = runner.last_outcome
        assert outcome.flush.cancelled and outcome.flush.wrote == f["afterWrite"]

    if phase == "cancel":
        asyncio.run(cancel())
        return

    entry = catalog.get_session_entry(f["key"])
    events = catalog.read_transcript(f["id"], session_key=f["key"]).events
    snapshot = {
        "id": entry["sessionId"], "cycle": entry["compactionCount"], "flush": entry.get("memoryFlush"),
        "note": (workspace / f["day"]).read_bytes().hex(),
        "messages": [[e["message"]["role"], e["message"]["content"]] for e in events if e["type"] == "message"],
    }

    async def retry(turn):
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "NO_REPLY"}]})

    result = asyncio.run(runner.run_turn("Continue.", execute=model, execute_flush=retry))
    assert result.ready and result.flush is not None and not result.flush.wrote
    assert catalog.get_session_entry(f["key"])["memoryFlush"] == {"kind": "succeeded", "compactionCount": f["cycle"]}
    return snapshot


def _openclaw_phase(root, phase):
    checkout = os.environ.get("OPENCLAW_ORACLE_REPO")
    if not checkout:
        pytest.skip("Set OPENCLAW_ORACLE_REPO to run the pinned OpenClaw checks")
    checkout = Path(checkout).resolve()
    node = Path(shutil.which("node") or "")
    reference = _validate_reference(checkout, node, PIN)
    assert reference["tree"] == PIN["tree"] and reference["nodeVersion"] == "v" + PIN["releaseNode"]
    env = {"HOME": str(root), "PATH": str(node.parent) + os.pathsep + os.defpath, "TZ": "UTC",
           "FLUSH_CASE_DIR": str(root), "FLUSH_PHASE": phase}
    _run_native_suite(checkout, node, env, "src/auto-reply/reply",
                      Path(__file__).with_name("openclaw_flush_cancel.probe.ts").resolve(), "--pool=forks")
    if phase == "reopen":
        return json.loads((root / "reopen.json").read_bytes())


@pytest.mark.parametrize("backend", ["sdk", "openclaw"])
@pytest.mark.parametrize("after_write", [False, True], ids=["before-write", "after-write"])
def test_cancelled_flush_survives_reopen(tmp_path, backend, after_write):
    (tmp_path / "case.json").write_text(json.dumps({**CASE, "afterWrite": after_write}))
    target = tmp_path / "workspace" / CASE["day"]
    target.parent.mkdir(parents=True)
    target.write_bytes(CASE["seed"].encode())
    expected = (CASE["seed"] + (CASE["line"] if after_write else "")).encode()
    for phase in ("cancel", "reopen"):
        if backend == "sdk":
            with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
                observed = pool.submit(_sdk_phase, tmp_path, phase).result(timeout=60)
        else:
            observed = _openclaw_phase(tmp_path, phase)
        assert target.read_bytes() == expected

    # A text-only user message has both a string and a block-list representation.
    messages = [[role, [{"type": "text", "text": content}] if isinstance(content, str) else content]
                for role, content in observed.pop("messages")]
    assert messages == [[role, [{"type": "text", "text": CASE[key]}]]
                        for role, key in (("user", "user"), ("assistant", "answer"))]
    assert observed == {"id": CASE["id"], "cycle": CASE["cycle"], "flush": CASE["prior"], "note": expected.hex()}
