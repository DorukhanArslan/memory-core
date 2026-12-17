"""Compare a cancelled foreground queue and provider overflow retry decisions."""
import asyncio
import json

from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.host import HostModelResult, HostSessionRunner
from memory_remains.overflow_recovery import decide_provider_overflow_recovery, resolve_context_overflow_error
from memory_remains.session_catalog import MemorySessionCatalog

OVERFLOW = "Context window exceeded: requested 12000 tokens"
CASES = {
    "ordinary": {},
    "prompt overflow": {"error": OVERFLOW},
    "quota": {"error": "429 Too Many Requests: request exceeds rate limit"},
    "aborted": {"error": OVERFLOW, "aborted": True},
    "signal owns interruption": {"error": OVERFLOW, "interrupted": True},
    "stale assistant error": {"error": "Invalid input format", "assistantError": OVERFLOW},
    "assistant overflow": {"assistant": {"role": "assistant", "stopReason": "error", "errorMessage": OVERFLOW},
                           "classification": {"kind": "context_overflow"}},
    "classified rate limit": {"assistant": {"role": "assistant", "stopReason": "error", "errorMessage": OVERFLOW},
                              "assistantError": OVERFLOW, "classification": {"kind": "reason", "reason": "rate_limit"}},
    "refusal": {"assistant": {"role": "assistant", "stopReason": "error", "errorMessage": OVERFLOW,
                             "diagnostics": [{"type": "provider_refusal"}]}, "assistantError": OVERFLOW},
    "bounded output": {"assistant": {"role": "assistant", "stopReason": "length",
                                    "usage": {"input": 30, "output": 60}}, "assistantError": OVERFLOW},
}


def decisions():
    rows = []
    for name, row in CASES.items():
        error = resolve_context_overflow_error(
            aborted=row.get("aborted", False), signal_owned_interruption=row.get("interrupted", False),
            prompt_error=row.get("error"), assistant=row.get("assistant"), classification=row.get("classification"),
            assistant_error_text=row.get("assistantError"), context_token_budget=8192)
        decision = decide_provider_overflow_recovery(
            error_text=error.text if error else None, context_tokens=8192, overflow_compaction_attempts=0,
            attempt_compaction_count=1)
        rows.append([name, "retry" if decision.should_retry else "none",
                     int(decision.should_retry), decision.next_overflow_compaction_attempts])
    return rows


async def observe_queue(tmp_path):
    workspace = tmp_path / "workspace"
    config = MemoryConfig(workspace_dir=workspace, flags=FeatureFlags(vector_search=False))
    def open_runner():
        return HostSessionRunner.open(workspace, catalog=MemorySessionCatalog(tmp_path / "catalog.sqlite"),
            session=SessionState.new(session_key="agent:main:main", session_id="orchard"), config=config,
            seed_bootstrap=False)
    runner = open_runner()
    log = []
    entered, noticed, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    async def owner(turn):
        log.append("owner started")
        entered.set()
        while not turn.cancelled:
            await asyncio.sleep(0.001)
        noticed.set()
        await release.wait()
        log.append("owner settled")
        return HostModelResult()
    active = asyncio.create_task(runner.run_turn("owner", request_id="owner", execute=owner))
    await asyncio.wait_for(entered.wait(), timeout=5)
    async def follow(source, name):
        async def execute(turn):
            log.append(name)
            turn.record_message({"role": "assistant", "content": [{"type": "text", "text": name}]})
            return HostModelResult()
        outcome = await source.run_turn(name, request_id=name, execute=execute)
        assert not outcome.failures
    followers = []
    for name in ("first", "withdrawn", "second"):
        followers.append(asyncio.create_task(follow(runner, name)))
        await asyncio.sleep(0)
    followers[1].cancel()
    active.cancel()
    try:
        await asyncio.wait_for(noticed.wait(), timeout=5)
        before_release = list(log)
    finally:
        release.set()
    outcomes = await asyncio.wait_for(asyncio.gather(active, *followers, return_exceptions=True), timeout=8)
    assert isinstance(outcomes[0], asyncio.CancelledError) and isinstance(outcomes[2], asyncio.CancelledError)
    assert outcomes[1] is outcomes[3] is None
    await follow(open_runner(), "after reopen")
    return {"beforeRelease": before_release, "log": log}


def test_foreground_queue_and_overflow(tmp_path, run_openclaw_probe):
    queue = asyncio.run(observe_queue(tmp_path))
    assert queue == {"beforeRelease": ["owner started"], "log": [
        "owner started", "owner settled", "first", "second", "after reopen"]}
    rows = decisions()
    assert [row[0] for row in rows if row[1] == "retry"] == ["prompt overflow", "assistant overflow"]
    (tmp_path / "overflow.json").write_text(json.dumps(CASES))
    run_openclaw_probe(tmp_path, "src/agents/embedded-agent-runner", "openclaw_foreground_admission.probe.ts",
                       FOREGROUND_CASE_DIR=str(tmp_path))
    assert queue == json.loads((tmp_path / "queue.json").read_bytes())
    assert rows == json.loads((tmp_path / "overflow-native.json").read_bytes())
