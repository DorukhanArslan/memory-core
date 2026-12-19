"""Follow persisted scheduled checks through idle admission, upgrades and restarts."""

from dataclasses import replace
from datetime import datetime
from threading import Event

import pytest

from memory_remains import HostKit, SessionState
from memory_remains.automation import (
    AutomationJob,
    FileAutomationStore,
    heartbeat_task_declaration_key,
    is_job_due,
)
from memory_remains.heartbeat_retirement import retire_heartbeat

NOW = int(datetime.fromisoformat("2026-12-04T08:59:55Z").timestamp() * 1000)
MAIN = SessionState.new(session_key="agent:main:main", session_id="owner")
OTHER = SessionState.new(session_key="agent:main:chat:other", session_id="other")


def test_default_monitor_setup_is_explicit_disabled_and_one_time(tmp_path):
    clock = NOW
    calls = []
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    store = FileAutomationStore(tmp_path)
    with kit.heartbeat_scheduler(MAIN, reply=lambda run: None):
        assert store.list_jobs() == []
    assert kit.heartbeat_scheduler(OTHER, reply=lambda run: None).setup() is None
    worker = kit.heartbeat_scheduler(MAIN, reply=lambda run: calls.append(run.turn.message))
    job = worker.setup()
    assert job == worker.setup() and job.name == "Proactive check (main)"
    assert not job.enabled and job.next_run_at_ms is None and job.every_ms == 1_800_000
    assert job.options["idleOnly"] and job.options["delivery"]["target"] == "owner"
    assert job.agent_turn["skipIfScratchEmpty"] and job.session_target == "session:agent:main:main"
    assert worker.set_enabled(job.name, True)
    clock += 1_800_000
    worker._check()
    assert len(calls) == 1  # A missing checklist still runs.
    assert store.write_scratch("main", "# Instructions\n\n", now_ms=clock).ok
    clock += 1_800_000
    worker._check()
    assert len(calls) == 1
    latest = store.list_session_job_runs("main", MAIN.session_key, job.id)[0]
    assert latest["status"] == "ok" and latest["deliverySuppressionReason"] == "empty"
    assert store.write_scratch("main", "Check the build.", now_ms=clock).ok
    clock += 1_800_000
    worker._check()
    assert len(calls) == 2 and "Check the build." in calls[-1]
    assert worker.cancel(job.name)
    worker.close()
    with kit.heartbeat_scheduler(MAIN, reply=lambda run: None) as reopened:
        assert reopened.setup() is None
    assert not store.list_jobs()


def test_pending_occurrence_survives_backoff_and_restart(tmp_path):
    clock = NOW - 1000
    seen = []
    store = FileAutomationStore(tmp_path)
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    worker = kit.heartbeat_scheduler(MAIN, reply=lambda run: seen.append(run.started_at_ms))
    job = worker.schedule("status", "Check status.", every="1s")
    clock = NOW
    worker._check()
    clock += 1000
    since = clock
    with kit.agent_activity(OTHER):
        for attempts, delay in enumerate((30, 60, 120, 240, 300, 300), 1):
            worker._check()
            [waiting] = store.list_jobs()
            retry = clock + 1000 * delay
            assert waiting.next_run_at_ms == since
            assert waiting.last_run_at_ms == NOW
            assert waiting.runtime_state["lastRunStatus"] == "ok"
            assert waiting.runtime_state["consecutiveErrors"] == 0
            assert waiting.running_at_ms is None
            episode = waiting.runtime_state["admissionDeferred"]
            assert (episode["attempts"], episode["sinceMs"], episode["retryAtMs"]) == (
                attempts,
                since,
                retry,
            )
            assert not is_job_due(waiting, retry - 1) and is_job_due(waiting, retry)
            clock = retry - 1
            worker._check()
            assert store.list_jobs() == [waiting]
            clock = retry
    worker.close()
    assert seen == [NOW] and len(store.list_session_job_runs("main", MAIN.session_key, job.id)) == 1
    clock += 1
    ran = Event()
    with kit.heartbeat_scheduler(MAIN, reply=lambda run: ran.set()):
        assert ran.wait(5)
    [done] = store.list_jobs()
    assert "admissionDeferred" not in done.runtime_state
    assert done.next_run_at_ms == clock + 1000
    assert len(store.list_session_job_runs("main", MAIN.session_key, job.id)) == 2


@pytest.mark.parametrize("idle_only", [True, False])
def test_cross_worker_claim_for_same_agent_respects_idle_only(tmp_path, idle_only):
    store = FileAutomationStore(tmp_path)
    clock = NOW - 1000
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    calls = []
    worker = kit.heartbeat_scheduler(MAIN, reply=lambda run: calls.append(run.started_at_ms))
    job = worker.schedule("status", "Check status.", every="1s", idle_only=idle_only)
    other = kit.heartbeat_scheduler(OTHER, reply=lambda run: None)
    peer = other.schedule("status", "Private task.", every="1s")
    clock = NOW
    claim = store.claim_session_job("main", OTHER.session_key, peer.id, clock)
    assert isinstance(claim, AutomationJob)
    worker._check()
    assert calls == ([] if idle_only else [NOW])
    assert other.cancel("status")
    clock += 30_000
    worker._check()
    assert calls == ([clock] if idle_only else [NOW, clock])
    [stored] = store.list_jobs()
    assert stored.id == job.id and stored.agent_turn["message"] == "Check status."


def test_recheck_active_hours_when_the_conversation_becomes_idle(tmp_path):
    clock = NOW - 1000
    calls = []
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    worker = kit.heartbeat_scheduler(MAIN, reply=lambda run: calls.append(run.started_at_ms))
    hours = {"start": "08:00", "end": "09:00", "timezone": "UTC"}
    job = worker.schedule("status", "Check status.", every="1s", active_hours=hours)
    clock = NOW
    with kit.agent_activity(MAIN):
        worker._check()
        clock += 5000
    worker._check()
    store = FileAutomationStore(tmp_path)
    [skipped] = store.list_jobs()
    assert skipped.id == job.id and skipped.runtime_state["lastRunStatus"] == "skipped"
    assert skipped.next_run_at_ms == clock + 1000
    assert not calls


def test_upgrade_preserves_id_and_disabled_slots_without_adopting_other_jobs(tmp_path):
    store = FileAutomationStore(tmp_path)
    old = AutomationJob(
        "old",
        "report",
        "main",
        60_000,
        "Report or HEARTBEAT_OK.",
        next_run_at_ms=NOW,
        anchor_ms=NOW - 60_000,
        declaration_key=heartbeat_task_declaration_key("main", "report"),
    )
    disabled = replace(
        old,
        id="off",
        name="off",
        enabled=False,
        declaration_key=heartbeat_task_declaration_key("main", "off"),
    )
    unrelated = replace(old, id="unrelated", declaration_key=None)
    store.save_jobs([old, disabled, unrelated])
    kit = HostKit.open(tmp_path, now_ms=lambda: NOW)
    with kit.heartbeat_scheduler(OTHER, reply=lambda run: None):
        assert store.list_jobs() == [old, disabled, unrelated]
    ran = Event()
    prompts = []

    def check(run):
        prompts.append(run.turn.prompt)
        ran.set()
        return "NO_REPLY"

    with kit.heartbeat_scheduler(MAIN, reply=check):
        assert ran.wait(5)
    completed, off, untouched = store.list_jobs()
    assert completed.id == old.id and completed.anchor_ms == old.anchor_ms
    assert completed.agent_turn["kind"] == "agentTurn" and completed.declaration_key is None
    assert completed.options["idleOnly"] and completed.next_run_at_ms == NOW + 60_000
    assert prompts == ["Report or NO_REPLY."]
    assert not off.enabled and off.next_run_at_ms == NOW and off.id == disabled.id
    assert untouched == unrelated


def test_migrated_tasks_use_their_own_prompts_and_preserve_checklist(tmp_path):
    store = FileAutomationStore(tmp_path)
    (tmp_path / "HEARTBEAT.md").write_text(
        "Private checklist.\n\ntasks:\n  - name: inbox\n    interval: 1h\n    prompt: Check inbox\n"
    )
    result = retire_heartbeat(store, now_ms=NOW)
    assert not result.warnings
    task = next(item for item in result.jobs if item.name == "inbox")
    calls = []
    kit = HostKit.open(tmp_path, now_ms=lambda: task.next_run_at_ms)
    worker = kit.heartbeat_scheduler(MAIN, reply=lambda run: calls.append(run.turn.prompt))
    worker._check()
    assert calls == ["Check inbox"]
    assert store.read_scratch("main").content.strip() == "Private checklist."


def test_reject_bad_policy_before_writing(tmp_path):
    kit = HostKit.open(tmp_path)
    worker = kit.heartbeat_scheduler(MAIN, reply=lambda run: None)
    with pytest.raises(TypeError):
        worker.schedule("bad", "Review.", idle_only="false")
    with pytest.raises(ValueError):
        worker.schedule("bad", "Review.", active_hours={"start": "24:00", "end": "24:00"})
    assert not FileAutomationStore(tmp_path).list_jobs()


@pytest.mark.parametrize("replace_after_claim", [False, True])
def test_replaced_monitor_cannot_read_or_write_a_new_checklist(tmp_path, replace_after_claim):
    clock = NOW
    store = FileAutomationStore(tmp_path)
    calls = []
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    worker = kit.heartbeat_scheduler(MAIN, reply=lambda run: calls.append(run.turn.prompt))
    monitor = worker.setup()
    worker.set_enabled(monitor.name, True)
    clock += monitor.every_ms
    [due] = store.list_jobs()
    if replace_after_claim:
        claim = worker._claim(due, clock)
        assert isinstance(claim, AutomationJob)
    store.enroll_heartbeat_monitor("main", "new")
    store.write_scratch("main", "Private replacement instructions.", now_ms=clock)
    if replace_after_claim:
        worker._execute(claim, clock)
    else:
        assert worker._claim(due, clock) == "not-due"
        worker._check()
    assert not calls
    assert store.read_scratch("main").content == "Private replacement instructions."


def test_migration_waits_for_an_active_legacy_task_and_preserves_its_declaration(tmp_path):
    store = FileAutomationStore(tmp_path)
    old = AutomationJob(
        "old",
        "report",
        "main",
        60_000,
        "Report or HEARTBEAT_OK.",
        next_run_at_ms=NOW,
        declaration_key=heartbeat_task_declaration_key("main", "report"),
    )
    store.save_jobs([replace(old, queued_at_ms=NOW)])
    kit = HostKit.open(tmp_path, now_ms=lambda: NOW)
    worker = kit.heartbeat_scheduler(MAIN, reply=lambda run: None)
    with pytest.raises(ValueError, match="in progress"):
        worker.schedule(old.name, old.text, every="1m")
    assert store.list_jobs() == [replace(old, queued_at_ms=NOW)]
    store.save_jobs([old])
    for _ in range(2):
        registered = worker.schedule(old.name, old.text, every="1m")
        assert registered.id == old.id and registered.agent_turn["message"] == "Report or NO_REPLY."
    assert store.list_jobs() == [registered]


def test_canonical_session_key_protects_incognito_and_waits_on_aliases(tmp_path):
    clock = NOW
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    with pytest.raises(ValueError, match="incognito"):
        kit.heartbeat_scheduler(
            replace(MAIN, session_key="dashboard:incognito-test"), reply=lambda run: None
        )
    calls = []
    worker = kit.heartbeat_scheduler(
        replace(MAIN, session_key="AGENT:MAIN:MAIN"),
        reply=lambda run: calls.append(run.started_at_ms),
    )
    job = worker.schedule("test", "Check.", idle_only=False)
    clock = job.next_run_at_ms
    with kit.agent_activity(MAIN):
        worker._check()
    assert not calls
    worker._check()
    assert calls == [clock]


@pytest.mark.parametrize("repair_at_start", [True, False])
def test_dead_worker_in_a_different_session_does_not_block_agent(
    tmp_path, monkeypatch, repair_at_start
):
    from memory_remains.host import lifecycle

    here = {"host": "local", "pid": 100, "start": 10}
    monkeypatch.setattr(lifecycle, "_writer_process", lambda: here)
    monkeypatch.setattr(lifecycle, "pid_definitely_dead", lambda pid: pid == 101)
    store = FileAutomationStore(tmp_path)
    clock = NOW - 1000
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    other = kit.heartbeat_scheduler(OTHER, reply=lambda run: None)
    peer = other.schedule("peer", "Check status.", every="1s")
    ran = Event()
    worker = kit.heartbeat_scheduler(MAIN, reply=lambda run: ran.set())
    worker.schedule("status", "Check reports.", every="1s")
    clock = NOW
    receipt = store.claim_session_job(
        "main", OTHER.session_key, peer.id, clock, expected=peer, worker={**here, "pid": 101}
    )
    assert isinstance(receipt, AutomationJob)
    if repair_at_start:
        with worker:
            assert ran.wait(5)
    else:
        worker._check()
        assert ran.is_set()
    [interrupted] = store.list_session_job_runs("main", OTHER.session_key, peer.id)
    assert interrupted["runId"] == receipt.runtime_state["runningReceiptId"]
    assert interrupted["status"] == "error" and interrupted["deliveryStatus"] == "unknown"
    assert not store.list_session_job_runs("main", MAIN.session_key, peer.id)
    repaired, own = store.list_jobs()
    assert repaired.running_at_ms is None and repaired.next_run_at_ms == clock + 30_000
    assert own.runtime_state["lastRunStatus"] == "ok"
