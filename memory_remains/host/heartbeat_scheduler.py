"""An opt-in timer for one session's ordinary automation jobs."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from inspect import isasyncgenfunction, iscoroutinefunction, isgeneratorfunction
import logging
from threading import Event, Lock, Thread, current_thread
from typing import TYPE_CHECKING

from memory_remains.automation import (
    AutomationJob,
    FileAutomationStore,
    admission_time_ms,
    is_job_due,
)
from memory_remains.automation_reply import AutomationReply, resolve_automation_reply
from memory_remains.heartbeat import DEFAULT_HEARTBEAT_EVERY, resolve_heartbeat_interval_ms
from memory_remains.heartbeat_policy import validate_active_hours, within_active_hours
from memory_remains.host.agent_activity import activity_key, admit, busy, subscribe
from memory_remains.host.heartbeat_run import HeartbeatRun, ScheduledHeartbeatWake, _require_sync
from memory_remains.host.session import SessionState
from memory_remains.session_visibility import (
    is_incognito_session_key,
    normalize_session_agent_id,
    resolve_session_agent_id,
)
from memory_remains.tools.common import format_error_message

if TYPE_CHECKING:
    from memory_remains.host.kit import HostKit

_log = logging.getLogger(__name__)
# Recheck changes made by other processes and wall-clock adjustments.
_RESCAN_SECONDS = 60.0
_BUSY_RECHECK_SECONDS = 0.25


class HeartbeatScheduler:
    """Run this agent's saved heartbeat tasks serially while the application is open.

    Constructing the scheduler starts no thread. Use one scheduler per target session.
    The callbacks run on the worker thread. The host controls the model and destination.
    """

    def __init__(
        self,
        kit: HostKit,
        session: SessionState,
        *,
        reply: Callable[[HeartbeatRun], str | None],
        send: Callable[[str], object] | None = None,
        is_agent_busy: Callable[[], bool] | None = None,
    ) -> None:
        from memory_remains.host.heartbeat_jobs import HeartbeatJobs

        agent = kit.memory.config.agent_id
        key = activity_key(normalize_session_agent_id(agent), session.session_key)
        if not key.startswith("agent:"):
            raise ValueError("Use a named session for scheduled checks")
        session = replace(session, session_key=key)
        if resolve_session_agent_id(key) != normalize_session_agent_id(agent):
            raise ValueError("The heartbeat session belongs to a different agent")
        if is_incognito_session_key(session.session_key) or session.entry.get("incognito") is True:
            raise ValueError("An incognito session cannot run persistent heartbeat tasks")
        callbacks = [reply, *(fn for fn in (send, is_agent_busy) if fn is not None)]
        for callback in callbacks:
            for fn in (callback, getattr(callback, "__call__", None)):
                if (
                    not callable(callback)
                    or iscoroutinefunction(fn)
                    or isasyncgenfunction(fn)
                    or isgeneratorfunction(fn)
                ):
                    raise TypeError("Heartbeat callbacks must be synchronous functions")
        if not isinstance(kit._automation_store, FileAutomationStore):
            raise TypeError("HeartbeatScheduler requires a FileAutomationStore")
        self._kit = kit
        self._agent = agent
        self._store = kit._automation_store
        self._jobs = HeartbeatJobs(self._store, agent, session.session_key)
        self._is_agent_busy = is_agent_busy
        self._session = session
        self._reply = reply
        self._send = send
        self._lock = Lock()
        self._wake = Event()
        self._closed = False
        self._worker: Thread | None = None
        self._removed_by_callback: str | None = None

    @property
    def session(self) -> SessionState:
        """Latest session snapshot. Delivery receipts belong to individual jobs."""
        return self._session

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("The heartbeat scheduler is closed")

    def setup(self) -> AutomationJob | None:
        """Provision the owner's disabled default monitor once during application setup."""
        with self._lock:
            self._ensure_open()
            return self._jobs.setup(self._kit._clock())

    def schedule(
        self,
        name: str,
        prompt: str,
        *,
        every: str = DEFAULT_HEARTBEAT_EVERY,
        idle_only: bool = True,
        active_hours: Mapping[str, str] | None = None,
    ) -> AutomationJob:
        """Persist an interval job. Identical declarations retain the original deadline."""
        interval = resolve_heartbeat_interval_ms(every)
        if not name.strip() or not prompt.strip() or interval is None:
            raise ValueError("Supply a task name, a prompt and a positive interval")
        if not isinstance(idle_only, bool):
            raise TypeError("idle_only must be a boolean")
        if active_hours is not None:
            validate_active_hours(active_hours)
        with self._lock:
            self._ensure_open()
            job = self._jobs.schedule(
                name.strip(),
                prompt,
                interval,
                self._kit._clock(),
                idle_only=idle_only,
                hours=active_hours,
            )
            self._wake.set()
            return job

    def set_enabled(self, name: str, enabled: bool) -> bool:
        """Pause or resume an existing job without replacing its history."""
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a boolean")
        return self._update(name, enabled)

    def cancel(self, name: str) -> bool:
        """Remove a schedule. A callback already in progress can finish."""
        return self._update(name, None)

    def _update(self, name: str, enabled: bool | None) -> bool:
        with self._lock:
            self._ensure_open()
            updated = self._jobs.update(name.strip(), self._kit._clock(), enabled=enabled)
            if updated and enabled is None and current_thread() is self._worker:
                self._removed_by_callback = name.strip()
            self._wake.set()
            return updated

    def start(self) -> HeartbeatScheduler:
        """Recover interrupted claims, spread missed slots and start the worker."""
        with self._lock:
            self._ensure_open()
            if self._worker is None:
                self._jobs.start(self._kit._clock())
                worker = Thread(target=self._run, name="heartbeat-scheduler", daemon=True)
                worker.start()
                self._worker = worker
        return self

    def close(self) -> None:
        """Stop future checks and wait for the active callback, keeping all schedules."""
        with self._lock:
            self._closed = True
            self._wake.set()
            worker = self._worker
        if worker is not None and worker is not current_thread():
            worker.join()

    def __enter__(self) -> HeartbeatScheduler:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _run(self) -> None:
        unsubscribe = subscribe(self._kit._root, self._agent, self._wake.set)
        try:
            while True:
                self._wake.clear()
                if self._closed:
                    return
                try:
                    delay = self._check()
                except Exception as exc:
                    _log.warning("Heartbeat scheduler check failed: %s", format_error_message(exc))
                    delay = _RESCAN_SECONDS
                self._wake.wait(delay)
        finally:
            unsubscribe()

    def _check(self) -> float:
        delay = _RESCAN_SECONDS
        for job in sorted(self._jobs.tasks(), key=lambda job: job.next_run_at_ms or 0):
            if self._closed:
                break
            at = admission_time_ms(job)
            if at is None or not is_job_due(job, at):
                continue
            now = self._kit._clock()
            if at > now:
                delay = min(delay, (at - now) / 1000)
                continue
            try:
                delay = min(delay, self._try_run(job, now))
            except Exception as exc:
                # An invalid job must not hold up unrelated checks.
                _log.warning("Heartbeat admission failed: %s", format_error_message(exc))
        return delay

    def _try_run(self, job: AutomationJob, now: int) -> float:
        idle_only = job.options.get("idleOnly") is True
        root, key = self._kit._root, self._session.session_key
        external_busy = False
        if idle_only and self._is_agent_busy is not None:
            if busy(root, self._agent, key, idle_only=False):
                return _RESCAN_SECONDS
            if not within_active_hours(job, now, self._kit._timezone):
                return self._outside_hours(job, now)
            external_busy = self._is_agent_busy()
            _require_sync(external_busy)
            if type(external_busy) is not bool:
                raise TypeError("is_agent_busy must return a boolean")
            now = self._kit._clock()

        # A conversation can start while the external probe is waiting. Reserve
        # only after it returns so the target still takes priority over a retry.
        with admit(root, self._agent, key, idle_only=idle_only) as blocker:
            if self._closed or blocker == "target":
                return _RESCAN_SECONDS
            if not within_active_hours(job, now, self._kit._timezone):
                return self._outside_hours(job, now)
            if blocker == "agent" or external_busy:
                return self._jobs.defer(job, now, self._kit._timezone)
            claim = self._claim(job, now)
            if claim == "agent-busy":
                return self._jobs.defer(job, now, self._kit._timezone)
            if isinstance(claim, str):
                return _BUSY_RECHECK_SECONDS
            self._execute(claim, now)
            return 0.0

    def _claim(self, job: AutomationJob, now: int) -> AutomationJob | str:
        from memory_remains.host.lifecycle import _writer_process

        return self._store.claim_session_job(
            self._agent,
            self._session.session_key,
            job.id,
            now,
            expected=job,
            worker=_writer_process(),
        )

    def _outside_hours(self, job: AutomationJob, now: int) -> float:
        if (job.calendar_schedule or {}).get("kind") == "at":
            return self._jobs.defer(job, now, self._kit._timezone, outside_hours=True)
        self._jobs.skip_outside_hours(job, now)
        return 0.0

    def _execute(self, claim: AutomationJob, now: int) -> None:
        wake = ScheduledHeartbeatWake(claim)
        delivered = None
        error = None
        text = ""
        empty_checklist = False
        self._removed_by_callback = None

        def notify(text: str) -> object:
            # A check can retire itself and send its final message. Withdrawal
            # by another turn or replacement of its owner revokes delivery.
            if self._removed_by_callback != claim.name and not self._jobs.can_deliver(claim):
                raise RuntimeError("The scheduled check was withdrawn before delivery")
            assert self._send is not None
            return self._send(text)

        try:
            run = self._kit._prepare_heartbeat_run(
                self._session,
                due=[claim],
                started_at=now,
                source="interval",
                reason=wake.reason,
                context_mode="full",
                runtime_context=None,
                offer_tools=True,
                ensure=True,
                scheduled_wake=wake,
            )
            announce = claim.options.get("delivery", {}).get("mode") == "announce"
            result = run.dispatch(
                self._reply, send=notify if announce and self._send is not None else None
            )
            self._session = result.session
            delivered = run.delivered
            if result.status == "failed":
                error = result.reason
            elif result.status == "skipped":
                empty_checklist = True
                delivered = False
            elif result.outcome and result.outcome.decision.deliver:
                text = format_error_message(result.outcome.decision.text)
            else:
                delivered = False
        except Exception as exc:
            error = format_error_message(exc)
        if empty_checklist:
            reply = AutomationReply("ok", "Automation scratch is explicitly empty", None, "empty")
        else:
            reply = resolve_automation_reply(text, error=error, terminal_silent=not text)
        self._store.complete_session_job(
            claim,
            reply,
            ended_at_ms=self._kit._clock(),
            delivered=delivered,
            delivery_error=error if delivered is False else None,
        )
