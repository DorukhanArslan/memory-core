"""Verify that due heartbeats wait for the right work and wake when it settles."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from memory_remains import (
    FeatureFlags,
    HostKit,
    HostModelResult,
    HostSessionRunner,
    MemoryConfig,
    SessionState,
    TurnUsage,
)
from memory_remains.automation import FileAutomationStore
from memory_remains.session_catalog import MemorySessionCatalog

NOW = 1_800_000_000_000
RETRY = NOW + 30_000
SESSION = SessionState.new(
    session_key="agent:main:heartbeat", session_id="scheduler", kind="heartbeat"
)
CHAT = SessionState.new(session_key="agent:main:main", session_id="chat")


def _assert_deferred(root, job):
    saved = next(item for item in FileAutomationStore(root).list_jobs() if item.id == job.id)
    assert saved.next_run_at_ms == job.next_run_at_ms == NOW
    assert saved.runtime_state["admissionDeferred"] == {
        "reason": "Automation deferred while its agent is busy",
        "sinceMs": NOW,
        "attempts": 1,
        "retryAtMs": RETRY,
    }


def test_sibling_activity_defers_until_retry_but_another_agent_does_not(tmp_path):
    clock = NOW - 1_000
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    other = HostKit.open(
        tmp_path,
        config=MemoryConfig(tmp_path, agent_id="other", flags=FeatureFlags(vector_search=False)),
    )
    calls = []
    worker = kit.heartbeat_scheduler(SESSION, reply=lambda run: calls.append(run.started_at_ms))
    job = worker.schedule("report", "Check reports.", every="1s", idle_only=True)
    clock = NOW
    with other.agent_activity(SessionState.new(session_key="agent:other:main", session_id="x")):
        with kit.agent_activity(CHAT):
            worker._check()
            _assert_deferred(tmp_path, job)
        clock = RETRY - 1
        worker._check()
        _assert_deferred(tmp_path, job)
        assert calls == []
        clock = RETRY
        worker._check()
        worker._check()
        assert calls == [RETRY]
    worker.close()


def test_opt_out_still_waits_for_its_target_session(tmp_path):
    clock = NOW - 1_000
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    calls = []
    worker = kit.heartbeat_scheduler(SESSION, reply=lambda run: calls.append(run.started_at_ms))
    worker.schedule("report", "Check reports.", every="1s", idle_only=False)
    clock = NOW
    with kit.agent_activity(CHAT):
        with kit.agent_activity(SESSION):
            assert worker._check() > 0
            assert calls == []
        worker._check()
        assert calls == [NOW]
    worker.close()


def test_external_activity_defers_only_idle_tasks_in_the_same_batch(tmp_path):
    clock = NOW - 60_000
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    active = True
    calls = []
    worker = kit.heartbeat_scheduler(
        SESSION,
        reply=lambda run: calls.append(run.scheduled_wake.job.name),
        is_agent_busy=lambda: active,
    )
    job = worker.schedule("idle", "Check reports.", every="1m")
    worker.schedule("parallel", "Check alerts.", every="1m", idle_only=False)
    clock = NOW
    worker._check()
    _assert_deferred(tmp_path, job)
    assert calls == ["parallel"]
    active = False
    clock = RETRY - 1
    worker._check()
    assert calls == ["parallel"]
    clock = RETRY
    worker._check()
    worker.close()
    assert calls == ["parallel", "idle"]


@pytest.mark.parametrize("action", ["cancel", "disable", "close"])
def test_deferred_task_cannot_run_after_withdrawal(tmp_path, action):
    clock = NOW - 1_000
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    calls = []
    worker = kit.heartbeat_scheduler(SESSION, reply=lambda run: calls.append(run.started_at_ms))
    job = worker.schedule("report", "Check reports.", every="1s", idle_only=True)
    clock = NOW
    with kit.agent_activity(CHAT):
        worker._check()
        _assert_deferred(tmp_path, job)
        if action == "cancel":
            assert worker.cancel("report")
        elif action == "disable":
            assert worker.set_enabled("report", False)
        else:
            worker.close()
    clock = RETRY
    worker._check()
    worker.close()
    assert calls == []
    saved = FileAutomationStore(tmp_path).list_jobs()
    if action == "cancel":
        assert saved == []
    elif action == "disable":
        assert saved[0].id == job.id and not saved[0].enabled
    else:
        _assert_deferred(tmp_path, job)


@pytest.mark.parametrize("close_while_waiting", [False, True])
def test_worker_wakes_on_turn_completion_unless_closed(tmp_path, monkeypatch, close_while_waiting):
    clock = NOW - 1_000
    root = tmp_path / "workspace"
    runner = HostSessionRunner.open(
        root, catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite"), session=CHAT
    )
    kit = HostKit.open(root, now_ms=lambda: clock)
    scanned, fired = Event(), Event()
    calls = []

    def reply(run):
        calls.append(run.started_at_ms)
        fired.set()
        return "NO_REPLY"

    worker = kit.heartbeat_scheduler(CHAT, reply=reply)
    job = worker.schedule("report", "Check reports.", every="1s", idle_only=True)
    clock = NOW
    check = worker._check

    def scan_without_polling():
        check()
        scanned.set()
        # Only an explicit notification can resume the worker within the test deadline.
        return 60

    monkeypatch.setattr(worker, "_check", scan_without_polling)

    async def foreground(turn):
        worker.start()
        assert await asyncio.to_thread(scanned.wait, 5)
        assert not fired.is_set()
        if close_while_waiting:
            worker.close()
        turn.record_message({"role": "assistant", "content": "Ready."})
        return HostModelResult(TurnUsage(20, 2))

    try:
        outcome = asyncio.run(runner.run_turn("Hello", execute=foreground))
        assert not outcome.failures
        if not close_while_waiting:
            assert fired.wait(5)
    finally:
        worker.close()
    if close_while_waiting:
        assert calls == []
        assert FileAutomationStore(root).list_jobs() == [job]
    else:
        assert calls == [NOW]


@pytest.mark.parametrize("host_busy", [False, True])
def test_target_turn_started_during_external_probe_takes_priority(tmp_path, host_busy):
    clock = NOW - 1_000
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    checking, release = Event(), Event()
    calls = []

    def probe():
        checking.set()
        assert release.wait(5)
        return host_busy

    worker = kit.heartbeat_scheduler(
        CHAT, reply=lambda run: calls.append(run.started_at_ms), is_agent_busy=probe
    )
    job = worker.schedule("report", "Check reports.", every="1s")
    clock = NOW
    with ThreadPoolExecutor(max_workers=1) as pool:
        scan = pool.submit(worker._check)
        assert checking.wait(5)
        with kit.agent_activity(CHAT):
            release.set()
            scan.result(timeout=5)
            assert not calls
            assert FileAutomationStore(tmp_path).list_jobs() == [job]
    host_busy = False
    worker._check()
    worker.close()
    assert calls == [NOW]
