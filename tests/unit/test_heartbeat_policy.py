from dataclasses import replace
from datetime import datetime

import pytest

from memory_remains.automation import AutomationJob
from memory_remains.heartbeat_policy import (
    defer_missed_jobs,
    recover_interrupted,
    validate_active_hours,
    within_active_hours,
)
from memory_remains.host import lifecycle

NOW = 1_800_000_000_000
JOB = AutomationJob(
    id="check",
    agent_id="main",
    name="Check",
    every_ms=60_000,
    text="Check the inbox.",
    next_run_at_ms=NOW - 1,
)


@pytest.fixture
def claim(monkeypatch):
    here = {"host": "local", "pid": 100, "start": 10}
    monkeypatch.setattr(lifecycle, "_writer_process", lambda: here)
    monkeypatch.setattr(lifecycle, "process_start_time", lambda pid: 10)
    monkeypatch.setattr(lifecycle, "pid_definitely_dead", lambda pid: pid == 101)
    return replace(
        JOB,
        running_at_ms=NOW - 5_000,
        anchor_ms=NOW - 5_000,
        next_run_at_ms=NOW - 5_000,
        runtime_state={
            "heartbeatWorker": {**here, "pid": 101},
            "runningReceiptId": "abc",
            "runningReceiptSessionKey": "agent:main:main",
            "startupCatchupAtMs": NOW - 5_000,
            "lastErrorReason": "timeout",
            "lastFailureNotificationDelivered": True,
        },
    )


def test_recovery_requires_a_running_marker_and_an_identifiably_dead_worker(claim):
    for marker in (None, False, -1):
        inactive = replace(claim, running_at_ms=marker)
        assert recover_interrupted(inactive, NOW) is inactive
    here = lifecycle._writer_process()
    for owner in (
        here,
        {**here, "pid": 102},  # Another live process
        {**here, "pid": 101, "host": "remote"},
        {**here, "pid": 101, "namespace": "other"},
        {"pid": 101},
        None,
    ):
        running = replace(claim, runtime_state={"heartbeatWorker": owner})
        assert recover_interrupted(running, NOW) is running


def test_interrupted_check_preserves_the_next_interval_without_replaying_delivery(claim):
    repaired = recover_interrupted(claim, NOW)
    assert repaired.running_at_ms is None and repaired.queued_at_ms is None
    assert repaired.updated_at_ms == NOW
    assert repaired.last_run_at_ms == NOW - 5_000
    assert repaired.next_run_at_ms == NOW + 55_000
    assert repaired.runtime_state == {
        "lastStatus": "error",
        "lastRunStatus": "error",
        "lastDurationMs": 5_000,
        "lastError": "cron: job interrupted by gateway restart",
        "lastDelivered": False,
        "lastDeliveryStatus": "unknown",
        "lastDeliveryError": "cron: job interrupted by gateway restart",
        "lastFailureNotificationDeliveryStatus": "not-requested",
    }
    assert "runningReceiptId" in claim.runtime_state
    assert recover_interrupted(repaired, NOW) is repaired
    assert defer_missed_jobs([repaired], NOW) == []


@pytest.mark.parametrize(
    "errors,delay", [(0, 30_000), (2, 60_000), (8, 3_600_000), (2.8, 60_000), ("8", 30_000)]
)
def test_interruption_applies_backoff_without_counting_as_another_failure(claim, errors, delay):
    job = replace(
        claim,
        every_ms=10_000,
        runtime_state={**claim.runtime_state, "consecutiveErrors": errors},
    )
    repaired = recover_interrupted(job, NOW)
    assert repaired.next_run_at_ms == NOW + delay
    assert repaired.runtime_state["consecutiveErrors"] == errors
    assert recover_interrupted(replace(job, enabled=False), NOW).next_run_at_ms is None


def test_interrupted_one_shot_runs_only_if_replaced_by_a_new_occurrence(claim):
    def at(stamp):
        return replace(
            claim,
            every_ms=None,
            next_run_at_ms=stamp,
            calendar_schedule={"kind": "at", "at": str(stamp)},
        )

    assert not recover_interrupted(at(claim.running_at_ms), NOW).enabled
    replacement = recover_interrupted(at(NOW - 1), NOW)
    assert replacement.enabled and replacement.next_run_at_ms == NOW - 1


def test_startup_staggers_only_missed_slots_and_keeps_original_order_for_ties():
    jobs = [
        JOB,
        replace(JOB, id="older", next_run_at_ms=NOW - 10_000),
        replace(JOB, id="tied", runtime_state={"lastRunStatus": "ok"}),
        replace(JOB, id="live", next_run_at_ms=NOW),
        replace(JOB, id="future", next_run_at_ms=NOW + 1),
        replace(JOB, id="disabled", enabled=False),
        replace(JOB, id="running", running_at_ms=NOW - 1),
        replace(JOB, id="queued", queued_at_ms=NOW - 1),
        replace(JOB, id="waiting", runtime_state={"admissionDeferred": {"retryAtMs": NOW}}),
    ]
    deferred = defer_missed_jobs(jobs, NOW)
    assert [(job.id, job.next_run_at_ms) for job in deferred] == [
        ("older", NOW + 120_000),
        ("check", NOW + 125_000),
        ("tied", NOW + 130_000),
    ]
    assert all(job.runtime_state["startupCatchupAtMs"] == job.next_run_at_ms for job in deferred)
    assert deferred[-1].runtime_state["lastRunStatus"] == "ok"
    assert jobs[2].runtime_state == {"lastRunStatus": "ok"}
    reopened = [AutomationJob.from_json(job.to_json()) for job in deferred]
    assert defer_missed_jobs(reopened, NOW + 60_000) == []


def test_startup_cannot_persist_an_out_of_range_timestamp():
    [disabled] = defer_missed_jobs([JOB], 8_640_000_000_000_000)
    assert not disabled.enabled and disabled.next_run_at_ms is None
    assert disabled.runtime_state["autoDisabled"]["reason"] == "schedule-errors"


def _active(start, end, **options):
    return replace(JOB, options={"activeHours": {"start": start, "end": end, **options}})


def _ms(iso):
    return int(datetime.fromisoformat(iso + "+00:00").timestamp() * 1000)


def test_user_and_local_time_windows_can_cross_midnight(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    zone = "Europe/Istanbul"
    window = _active("22:00", "04:00")
    assert within_active_hours(JOB, NOW, zone)
    assert not within_active_hours(window, _ms("2026-12-08T18:59:59.999"), zone)
    assert within_active_hours(window, _ms("2026-12-08T19:00"), zone)
    assert within_active_hours(window, _ms("2026-12-09T00:59"), zone)
    assert not within_active_hours(window, _ms("2026-12-09T01:00"), zone)
    midnight = _ms("2026-12-08T15:00")
    assert within_active_hours(_active("00:00", "00:01", timezone="local"), midnight, zone)
    assert not within_active_hours(_active("00:00", "00:01", timezone="user"), midnight, zone)
    assert not within_active_hours(_active("00:00", "00:00"), midnight, zone)
    assert within_active_hours(_active("00:00", "24:00"), midnight, zone)


def test_active_hours_track_both_folds_and_skip_missing_local_minutes():
    repeated = _active("01:15", "01:45", timezone="America/New_York")
    assert within_active_hours(repeated, _ms("2026-11-01T05:30"), "UTC")
    assert within_active_hours(repeated, _ms("2026-11-01T06:30"), "UTC")
    gap = _active("02:00", "03:00", timezone="America/New_York")
    assert not within_active_hours(gap, _ms("2026-03-08T06:59"), "UTC")
    assert not within_active_hours(gap, _ms("2026-03-08T07:00"), "UTC")


@pytest.mark.parametrize(
    "change",
    [
        {"start": "24:00"},
        {"end": "24:01"},
        {"start": "9:00"},
        {"end": "04:60"},
        {"timezone": "Mars/Crater"},
        {"timezone": None},
    ],
)
def test_invalid_windows_are_rejected(change):
    with pytest.raises(ValueError, match="activeHours"):
        validate_active_hours({"start": "08:00", "end": "17:00", **change})
