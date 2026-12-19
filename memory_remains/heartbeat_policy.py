"""OpenClaw's startup recovery and wall-clock policy for scheduled checks."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
import logging
import math
import re

from memory_remains.automation import (
    AutomationJob,
    _MAX_DATE_TIMESTAMP_MS,
    _as_safe_integer_in_range,
    compute_job_next_run_at_ms,
    error_backoff_ms,
    is_job_due,
)
from memory_remains.automation_schedule import _local_zone, absolute_time_ms
from memory_remains.current_time import calendar_instants, resolve_user_timezone

# src/cron/service/timer-constants.ts
_STARTUP_DELAY_MS = 120_000
_STAGGER_MS = 5_000
_INTERRUPTED = "cron: job interrupted by gateway restart"
_HH_MM = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def recover_interrupted(job: AutomationJob, now_ms: int) -> AutomationJob:
    """Close a dead scheduler's claim without replaying a possibly delivered turn."""
    started = job.running_at_ms
    worker = job.runtime_state.get("heartbeatWorker")
    if not isinstance(worker, dict) or started is None:
        return job
    if not _as_safe_integer_in_range(started, 0, _MAX_DATE_TIMESTAMP_MS):
        return job

    from memory_remains.host.lifecycle import _assert_writer_stopped, _writer_process

    # Unlike publication recovery, startup does not hold the session's process lane.
    if worker == _writer_process():
        return job
    try:
        _assert_writer_stopped({"activeMemoryPublicationProcess": worker})
    except RuntimeError:
        return job

    # markInterruptedStartupRun records the interruption without charging the job
    # for another failure. These claims have no proof that delivery never began.
    state = job.runtime_state.copy()
    for key in (
        "heartbeatWorker",
        "runningMonitorGeneration",
        "runningReceiptId",
        "runningReceiptSessionKey",
        "runningScheduleChangeId",
        "startupCatchupAtMs",
        "admissionDeferred",
        "lastErrorReason",
        "deliverySuppressionReason",
        "lastFailureNotificationDelivered",
        "lastFailureNotificationDeliveryError",
    ):
        state.pop(key, None)
    state.update(
        lastRunStatus="error",
        lastStatus="error",
        lastError=_INTERRUPTED,
        lastDurationMs=max(0, now_ms - started),
        lastDelivered=False,
        lastDeliveryStatus="unknown",
        lastDeliveryError=_INTERRUPTED,
        lastFailureNotificationDeliveryStatus="not-requested",
    )
    repaired = replace(
        job,
        running_at_ms=None,
        queued_at_ms=None,
        last_run_at_ms=started,
        updated_at_ms=now_ms,
        next_run_at_ms=None,
        runtime_state=state,
    )
    if not repaired.enabled:
        return repaired
    schedule = job.calendar_schedule or {}
    if schedule.get("kind") == "at":
        at = absolute_time_ms(schedule.get("at"))
        if at is not None and at > started and at == job.next_run_at_ms:
            return replace(repaired, next_run_at_ms=at)
        return replace(repaired, enabled=False)
    next_at = compute_job_next_run_at_ms(repaired, now_ms)
    state.pop("scheduleErrorCount", None)
    errors = state.get("consecutiveErrors")
    if type(errors) is not int:
        errors = math.floor(errors) if isinstance(errors, float) and math.isfinite(errors) else 0
    floor = max(now_ms, started) + error_backoff_ms(errors)
    if next_at is not None and next_at < floor <= _MAX_DATE_TIMESTAMP_MS:
        next_at = floor
    return replace(repaired, next_run_at_ms=next_at)


def defer_missed_jobs(jobs: Sequence[AutomationJob], now_ms: int) -> list[AutomationJob]:
    """Return replacements for agent jobs missed before the scheduler went live.

    The caller selects jobs it owns. A slot due exactly at startup is live. Pending
    admissions retain their retry deadline, even if the original slot is overdue.
    """
    missed = [
        job
        for job in jobs
        if is_job_due(job, now_ms)
        and job.next_run_at_ms != now_ms
        and "admissionDeferred" not in job.runtime_state
    ]
    missed.sort(key=lambda job: job.next_run_at_ms or 0)
    changes = []
    for index, job in enumerate(missed):
        at = now_ms + _STARTUP_DELAY_MS + index * _STAGGER_MS
        state = job.runtime_state.copy()
        if at > _MAX_DATE_TIMESTAMP_MS:
            state.pop("startupCatchupAtMs", None)
            state["autoDisabled"] = {
                "reason": "schedule-errors",
                "atMs": now_ms,
                "consecutiveErrors": 1,
            }
            changes.append(replace(job, enabled=False, next_run_at_ms=None, runtime_state=state))
        else:
            state["startupCatchupAtMs"] = at
            changes.append(replace(job, next_run_at_ms=at, runtime_state=state))
    return changes


def validate_active_hours(active: Mapping[str, str]) -> None:
    """Validate a job's activeHours before persistence or admission."""
    if not isinstance(active, Mapping):
        raise ValueError("activeHours must contain start and end")
    start, end = active.get("start"), active.get("end")
    if not (
        isinstance(start, str)
        and _HH_MM.fullmatch(start)
        and isinstance(end, str)
        and (end == "24:00" or _HH_MM.fullmatch(end))
    ):
        raise ValueError("activeHours requires HH:MM times with 24:00 allowed only for end")
    zone = active.get("timezone", "user")
    if zone not in ("local", "user") and (
        not isinstance(zone, str) or resolve_user_timezone(zone)[0] != zone
    ):
        raise ValueError("activeHours.timezone must be user, local or a valid time zone")


def within_active_hours(job: AutomationJob, now_ms: int, timezone: str) -> bool:
    """Compare the actual local minute, including both occurrences of a repeated hour."""
    if "activeHours" not in job.options:
        return True
    active = job.options["activeHours"]
    validate_active_hours(active)
    name = active.get("timezone", "user")
    if name == "local":
        zone = _local_zone(None)
    else:
        _, zone = resolve_user_timezone(timezone if name == "user" else name)
    _, local, _ = calendar_instants(now_ms, zone)
    minute = f"{local.hour:02d}:{local.minute:02d}"
    start, end = active["start"], active["end"]
    if start <= end:
        return start <= minute < end
    return minute >= start or minute < end


def defer_admission(
    job: AutomationJob, now_ms: int, *, outside_hours: bool, timezone: str
) -> AutomationJob:
    """Retain an unstarted occurrence without adding a failure or advancing the slot."""
    previous = job.runtime_state.get("admissionDeferred") or {}
    attempts = previous.get("attempts", 0) + 1
    retry_at = now_ms + min(300_000, 30_000 * 2 ** min(attempts - 1, 4))
    reason = "Automation deferred while its agent is busy"
    if outside_hours:
        reason = "Outside this automation's active hours"
        # A one-shot can retry as soon as the window opens within this delay.
        for minute in range(now_ms - now_ms % 60_000 + 60_000, retry_at, 60_000):
            if within_active_hours(job, minute, timezone):
                retry_at = minute
                break
    if attempts == 5:
        logging.getLogger(__name__).warning(
            "Automation %s still waiting after five attempts", job.id
        )
    deferred = {
        "reason": reason,
        "sinceMs": previous.get("sinceMs", now_ms),
        "attempts": attempts,
        "retryAtMs": retry_at,
    }
    return replace(job, runtime_state={**job.runtime_state, "admissionDeferred": deferred})
