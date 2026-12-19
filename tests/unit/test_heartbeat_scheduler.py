"""Exercise the real worker and the reservations shared by independent hosts."""

from dataclasses import replace
from threading import Barrier, Event, Thread, current_thread

import pytest

from memory_remains import HeartbeatScheduler, HostKit, SessionState
from memory_remains.automation import FileAutomationStore
from memory_remains.host.heartbeat_jobs import HeartbeatJobs

NOW = 1_800_000_000_000
SESSION = SessionState.new(
    session_key="agent:main:heartbeat", session_id="scheduler", kind="heartbeat"
)


def test_real_timer_wakes_for_new_tasks_and_delivers_repeated_alerts(tmp_path):
    kit = HostKit.open(tmp_path)
    checks, sent = [], []
    done = Event()

    def check(run):
        checks.append((current_thread(), run.turn.message))
        if len(checks) == 1:
            return "NO_REPLY"
        if len(checks) == 3:
            done.set()
        return "The report is ready."

    worker = kit.heartbeat_scheduler(SESSION, reply=check, send=sent.append)
    assert isinstance(worker, HeartbeatScheduler)
    with worker:
        assert worker.start() is worker
        worker.schedule("report", "Check the report.", every="30ms")
        assert done.wait(5)
    worker.close()
    assert len(checks) >= 3
    assert len({thread for thread, _ in checks}) == 1
    assert not checks[0][0].is_alive()
    assert all("Check the report." in text for _, text in checks)
    assert sent == ["The report is ready."] * (len(checks) - 1)
    assert "lastHeartbeatText" not in worker.session.entry
    assert "lastHeartbeatText" not in SESSION.entry
    with pytest.raises(RuntimeError, match="closed"):
        worker.start()


def test_restart_defers_a_missed_slot_and_runs_it_once(tmp_path):
    clock = NOW
    calls = []
    ran = Event()

    def check(run):
        calls.append(run.started_at_ms)
        ran.set()
        return "NO_REPLY"

    def scheduler():
        return HostKit.open(tmp_path, now_ms=lambda: clock).heartbeat_scheduler(
            SESSION, reply=check
        )

    first = scheduler()
    job = first.schedule("updates", "Check for updates.")
    assert job.next_run_at_ms == NOW + 1_800_000
    clock += 10_000_000
    first.close()
    assert calls == []
    second = scheduler()
    assert second.schedule("updates", "Check for updates.", every="30m") == job
    with second:
        [deferred] = FileAutomationStore(tmp_path).list_jobs()
        assert deferred.next_run_at_ms == clock + 120_000
        assert not ran.is_set()
        clock += 120_000
        second._wake.set()
        assert ran.wait(5)
    assert calls == [clock]
    [saved] = FileAutomationStore(tmp_path).list_jobs()
    assert saved.next_run_at_ms == clock + 1_800_000
    assert saved.running_at_ms is None
    assert saved.runtime_state["lastRunStatus"] == "ok"


def test_only_due_heartbeat_tasks_for_this_agent_run(tmp_path):
    kit = HostKit.open(tmp_path, now_ms=lambda: NOW)
    store = FileAutomationStore(tmp_path)
    ran, seen = Event(), []

    def check(run):
        seen.append([job.id for job in run.jobs])
        ran.set()

    worker = kit.heartbeat_scheduler(SESSION, reply=check)
    due = replace(worker.schedule("check", "Review status."), next_run_at_ms=NOW)
    other = [
        replace(due, id="disabled", enabled=False),
        replace(due, id="queued", queued_at_ms=NOW),
        replace(due, id="running", agent_id="other", running_at_ms=NOW),
        replace(due, id="future", next_run_at_ms=NOW + 10_000),
        replace(due, id="unscheduled", next_run_at_ms=None),
        replace(due, id="ordinary", declaration_key=None),
        replace(
            due, id="session", text="", agent_turn={"kind": "agentTurn", "message": "Other job"}
        ),
        replace(due, id="other-agent", agent_id="other"),
    ]
    store.save_jobs([*other, due])
    with worker:
        assert ran.wait(5)
    assert seen == [[due.id]]
    assert [j for j in store.list_jobs() if j.id != due.id] == other


def test_two_workers_race_for_one_slot(tmp_path, monkeypatch):
    store = FileAutomationStore(tmp_path)
    kit = HostKit.open(tmp_path, now_ms=lambda: NOW)
    ready = Barrier(2, timeout=5)
    calls = []
    finished = Event()

    def check(run):
        calls.append(run.scheduled_wake.job.id)
        finished.set()
        return "NO_REPLY"

    first = kit.heartbeat_scheduler(SESSION, reply=check)
    second = HostKit.open(tmp_path, now_ms=lambda: NOW).heartbeat_scheduler(SESSION, reply=check)
    job = first.schedule("inbox", "Check inbox.")
    store.save_jobs([replace(job, next_run_at_ms=NOW)])
    tasks = HeartbeatJobs.tasks

    def race(self, data=None):
        snapshot = tasks(self, data)
        if data is None and snapshot[0].running_at_ms is None and snapshot[0].next_run_at_ms == NOW:
            ready.wait()
        return snapshot

    monkeypatch.setattr(HeartbeatJobs, "tasks", race)
    with first, second:
        assert finished.wait(5)
    assert calls == [job.id]
    assert store.list_jobs()[0].next_run_at_ms == NOW + job.every_ms


def test_close_waits_for_active_callback_and_cancel_cannot_revive_job(tmp_path):
    kit = HostKit.open(tmp_path, now_ms=lambda: NOW)
    store = FileAutomationStore(tmp_path)
    entered, release, closed = Event(), Event(), Event()
    calls = []

    def check(run):
        calls.append(run.jobs[0].name)
        entered.set()
        release.wait(5)
        return "Withdrawn alert"

    sent = []
    worker = kit.heartbeat_scheduler(SESSION, reply=check, send=sent.append)
    for name in ("first", "second"):
        job = worker.schedule(name, "Review status.")
        store.save_jobs([replace(job, next_run_at_ms=NOW)])

    def close():
        worker.close()
        closed.set()

    worker.start()
    assert entered.wait(5)
    closer = Thread(target=close)
    try:
        assert worker.cancel("first")
        assert not worker.cancel("first")
        closer.start()
        assert not closed.wait(0.05)
    finally:
        release.set()
        worker.close()
    closer.join(5)
    assert closed.is_set()
    assert calls == ["first"] and not sent
    [remaining] = store.list_jobs()
    assert remaining.name == "second" and remaining.next_run_at_ms == NOW


@pytest.mark.parametrize("failure", ["model", "delivery"])
def test_callback_failure_backs_off_but_other_due_tasks_still_run(tmp_path, failure):
    kit = HostKit.open(tmp_path, now_ms=lambda: NOW)
    store = FileAutomationStore(tmp_path)
    ran = Event()

    def check(run):
        if run.jobs[0].name == "healthy":
            ran.set()
            return "NO_REPLY"
        if failure == "model":
            raise RuntimeError("model unavailable")
        return "New message."

    def notify(text):
        raise RuntimeError("delivery unavailable")

    worker = kit.heartbeat_scheduler(SESSION, reply=check, send=notify)
    for name in ("failing", "healthy"):
        job = worker.schedule(name, "Review status.", every="1s")
        store.save_jobs([replace(job, next_run_at_ms=NOW)])
    with worker:
        assert ran.wait(5)
    failing, healthy = store.list_jobs()
    assert failing.next_run_at_ms == NOW + 30_000
    assert failing.runtime_state["lastRunStatus"] == "error"
    assert failure in failing.runtime_state["lastError"]
    expected = "not-delivered" if failure == "delivery" else "unknown"
    assert failing.runtime_state["lastDeliveryStatus"] == expected
    assert healthy.runtime_state["lastRunStatus"] == "ok"
    assert "lastHeartbeatText" not in worker.session.entry


def test_invalid_session_and_conflicting_registration_do_not_overwrite_jobs(tmp_path):
    kit = HostKit.open(tmp_path, now_ms=lambda: NOW)
    store = FileAutomationStore(tmp_path)
    for session in (
        replace(SESSION, session_key="agent:other:main"),
        replace(SESSION, entry={"incognito": True}),
        replace(SESSION, session_key="agent:main:dashboard:incognito-test"),
    ):
        with pytest.raises(ValueError):
            kit.heartbeat_scheduler(session, reply=lambda run: None)
    worker = kit.heartbeat_scheduler(SESSION, reply=lambda run: None)
    for bad in ("", "0", "nonsense", "-1s"):
        with pytest.raises(ValueError):
            worker.schedule("inbox", "Check inbox.", every=bad)
    original = replace(worker.schedule("inbox", "Check inbox."), enabled=False)
    store.save_jobs([original])
    assert worker.schedule("inbox", "Check inbox.") == original
    with pytest.raises(ValueError, match="Cancel"):
        worker.schedule("inbox", "Changed.")
    assert store.list_jobs() == [original]
    assert worker.cancel("inbox")
    assert not store.list_jobs()


def test_async_callbacks_cannot_report_a_false_delivery(tmp_path):
    class AsyncSender:
        async def __call__(self, text):
            pass

    kit = HostKit.open(tmp_path, now_ms=lambda: NOW)

    async def stream(run):
        yield "Unexpected fragment"

    with pytest.raises(TypeError, match="synchronous"):
        kit.heartbeat_scheduler(SESSION, reply=stream)
    with pytest.raises(TypeError, match="synchronous"):
        kit.heartbeat_scheduler(SESSION, reply=lambda run: "Alert", send=AsyncSender())

    attempted = Event()

    def wrapped_send(text):
        attempted.set()
        return AsyncSender()(text)

    worker = kit.heartbeat_scheduler(SESSION, reply=lambda run: "Alert", send=wrapped_send)
    job = worker.schedule("report", "Review status.")
    store = FileAutomationStore(tmp_path)
    store.save_jobs([replace(job, next_run_at_ms=NOW)])
    with worker:
        assert attempted.wait(5)
    assert store.list_jobs()[0].runtime_state["lastRunStatus"] == "error"
    assert "lastHeartbeatText" not in worker.session.entry


def test_one_disappearing_task_does_not_block_another_due_job(tmp_path):
    kit = HostKit.open(tmp_path, now_ms=lambda: NOW)
    store = FileAutomationStore(tmp_path)
    seen, done = [], Event()

    def check(run):
        name = run.jobs[0].name
        seen.append(name)
        if name == "first":
            store.save_jobs([], remove=[removed.id])
        if name == "last":
            done.set()
        return "NO_REPLY"

    worker = kit.heartbeat_scheduler(SESSION, reply=check)
    tasks = [worker.schedule(name, "Review status.") for name in ("first", "removed", "last")]
    removed = tasks[1]
    store.save_jobs([replace(job, next_run_at_ms=NOW) for job in tasks])
    with worker:
        assert done.wait(5)
    assert seen == ["first", "last"]


@pytest.mark.parametrize("replace_job", [False, True])
def test_cancel_racing_a_claim_never_removes_a_replacement(tmp_path, replace_job):
    store = FileAutomationStore(tmp_path)
    kit = HostKit.open(tmp_path, automation_store=store, now_ms=lambda: NOW)
    worker = kit.heartbeat_scheduler(SESSION, reply=lambda run: None)
    job = worker.schedule("report", "Review status.")
    other = FileAutomationStore(tmp_path)
    claim = other.claim_session_job("main", SESSION.session_key, job.id, job.next_run_at_ms)
    assert not isinstance(claim, str)
    if replace_job:
        other.save_jobs([replace(job, id="replacement")], remove=[job.id])
    assert worker.cancel("report") is not replace_job
    assert store.list_jobs() == ([replace(job, id="replacement")] if replace_job else [])


def test_reopen_keeps_both_delivery_receipts_for_repeated_alerts(tmp_path):
    clock = NOW
    store = FileAutomationStore(tmp_path)
    session = SESSION
    alerts = []
    for count in (1, 2):
        checked = Event()

        def check(run):
            checked.set()
            return "Meeting in ten minutes."

        kit = HostKit.open(tmp_path, now_ms=lambda: clock)
        worker = kit.heartbeat_scheduler(session, reply=check, send=alerts.append)
        worker.schedule("calendar", "Check the calendar.", every="1m")
        clock += 60_000
        with worker:
            assert checked.wait(5)
        session = SessionState.from_json(worker.session.to_json())
        [saved] = store.list_jobs()
        assert saved.runtime_state["lastDeliveryStatus"] == "delivered"
        assert saved.runtime_state["lastDelivered"] is True
        history = store.list_session_job_runs("main", SESSION.session_key, saved.id)
        assert len(history) == count
        assert all(row["delivered"] is True for row in history)
        assert store.list_session_job_runs("main", "agent:main:other", saved.id) == []
    assert alerts == ["Meeting in ten minutes."] * 2


def test_check_can_remove_itself_and_deliver_its_last_reply(tmp_path):
    clock = NOW
    kit = HostKit.open(tmp_path, now_ms=lambda: clock)
    sent = Event()

    def check(run):
        assert worker.cancel(run.jobs[0].name)
        return "Done."

    worker = kit.heartbeat_scheduler(SESSION, reply=check, send=lambda text: sent.set())
    clock = worker.schedule("status", "Check.").next_run_at_ms
    with worker:
        assert sent.wait(5)
    assert FileAutomationStore(tmp_path).list_jobs() == []
