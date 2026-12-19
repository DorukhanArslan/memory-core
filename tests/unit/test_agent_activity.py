"""Foreground and heartbeat admission use the same workspace and agent scope."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest

from memory_remains import HostModelResult, HostSessionRunner, SessionState, TurnUsage
from memory_remains.host.agent_activity import admit, agent_activity, busy, subscribe
from memory_remains.host.managed_session import ManagedHostSession
from memory_remains.session_catalog import MemorySessionCatalog


SESSION = SessionState.new(session_key="agent:main:main", session_id="foreground")


def test_target_and_agent_have_distinct_wake_conditions(tmp_path):
    wakes = []
    stop = subscribe(tmp_path, "main", lambda: wakes.append("wake"))
    try:
        with agent_activity(tmp_path, "main", "other"):
            with agent_activity(tmp_path / ".", "MAIN", "MAIN"):
                assert busy(tmp_path, "main", SESSION.session_key, idle_only=False)
                assert not busy(tmp_path, "main", "elsewhere", idle_only=False)
                assert busy(tmp_path, "main", "elsewhere", idle_only=True)
                assert not busy(tmp_path, "second", "main", idle_only=True)
                assert not busy(tmp_path / "elsewhere", "main", "main", idle_only=True)
            assert wakes == ["wake"]
            with admit(tmp_path, "main", "main", idle_only=False) as blocker:
                assert blocker is None
            with admit(tmp_path, "main", "main", idle_only=True) as blocker:
                assert blocker == "agent"
            assert wakes == ["wake"]
        assert wakes == ["wake", "wake"]
    finally:
        stop()
        stop()
    assert not list(tmp_path.iterdir())


def test_competing_workers_cannot_both_be_admitted(tmp_path):
    barrier = Barrier(2, timeout=5)
    wake = Event()
    stop = subscribe(tmp_path, "main", wake.set)

    def attempt(session):
        with admit(tmp_path, "main", session, idle_only=True) as blocker:
            barrier.wait()
            return blocker is None

    try:
        with admit(tmp_path, "main", "primary", idle_only=True) as blocker:
            assert blocker is None
        assert not wake.is_set()
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(attempt, ("one", "two"))) == [False, True]
        assert not wake.is_set()
    finally:
        stop()


def test_queued_and_cancelled_turns_keep_the_agent_busy_until_settlement(tmp_path):
    root = tmp_path / "workspace"
    runner = HostSessionRunner.open(
        root, catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite"), session=SESSION
    )
    wake = Event()
    stop = subscribe(root, "main", wake.set)

    async def scenario():
        first_started = asyncio.Event()
        release = asyncio.Event()
        second_started = asyncio.Event()

        async def first(turn):
            first_started.set()
            await release.wait()

        async def second(turn):
            second_started.set()
            assert not wake.is_set()
            assert busy(root, "main", "heartbeat", idle_only=True)
            turn.record_message({"role": "assistant", "content": "Ready."})
            return HostModelResult(TurnUsage(20, 2))

        initial = asyncio.create_task(runner.run_turn("First", execute=first))
        await asyncio.wait_for(first_started.wait(), timeout=5)
        assert busy(root, "main", "heartbeat", idle_only=True)
        withdrawn = asyncio.create_task(runner.run_turn("Withdrawn", execute=second))
        queued = asyncio.create_task(runner.run_turn("Second", execute=second))
        await asyncio.sleep(0)
        withdrawn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await withdrawn
        initial.cancel()
        await asyncio.sleep(0)
        assert not wake.is_set() and not second_started.is_set()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await initial
        outcome = await queued
        assert not outcome.failures
        assert second_started.is_set() and wake.is_set()
        assert not busy(root, "main", "heartbeat", idle_only=True)

    try:
        asyncio.run(asyncio.wait_for(scenario(), timeout=10))
    finally:
        stop()


def test_managed_session_holds_activity_through_delivery_failure(tmp_path):
    owner = ManagedHostSession.open(
        tmp_path, catalog=MemorySessionCatalog(tmp_path / "chat.sqlite")
    )
    runner = owner.runner(SESSION)
    wake = Event()
    stop = subscribe(tmp_path, "main", wake.set)

    async def check(turn):
        turn.record_message({"role": "assistant", "content": "Done."})
        return HostModelResult(TurnUsage(20, 2))

    async def deliver(outcome):
        assert busy(tmp_path, "main", SESSION.session_key, idle_only=False)
        assert not wake.is_set()
        raise RuntimeError("channel closed")

    async def scenario():
        try:
            with pytest.raises(RuntimeError, match="channel closed"):
                await runner.run_turn("Report", execute=check, deliver=deliver)
            assert wake.is_set()
            assert not busy(tmp_path, "main", "main", idle_only=True)
        finally:
            await owner.aclose()

    try:
        asyncio.run(scenario())
    finally:
        stop()
