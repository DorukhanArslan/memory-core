"""An opt-in timer for the explicit heartbeat tasks of one agent."""

from __future__ import annotations

from collections.abc import Callable
from inspect import isasyncgenfunction, iscoroutinefunction, isgeneratorfunction
import logging
from threading import Event, Lock, Thread, current_thread
from typing import TYPE_CHECKING
from uuid import uuid4

from memory_remains.automation import (
    AutomationJob,
    AutomationJobConflictError,
    FileAutomationStore,
    heartbeat_task_declaration_key,
    is_heartbeat_task_job,
    is_job_due,
)
from memory_remains.heartbeat import DEFAULT_HEARTBEAT_EVERY, resolve_heartbeat_interval_ms
from memory_remains.host.heartbeat_run import HeartbeatRun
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
_RESCAN_SECONDS = 30.0


class HeartbeatScheduler:
    """Run this agent's saved heartbeat tasks serially while the application is open.

    Constructing the scheduler starts no thread. Use one scheduler per agent and workspace.
    The callbacks run on the worker thread. The host controls the model and destination.
    """

    def __init__(
        self,
        kit: HostKit,
        session: SessionState,
        *,
        reply: Callable[[HeartbeatRun], str | None],
        send: Callable[[str], object] | None = None,
    ) -> None:
        agent = kit.memory.config.agent_id
        session_agent = resolve_session_agent_id(session.session_key, agent)
        if session_agent != normalize_session_agent_id(agent):
            raise ValueError("The heartbeat session belongs to a different agent")
        if is_incognito_session_key(session.session_key) or session.entry.get("incognito") is True:
            raise ValueError("An incognito session cannot run persistent heartbeat tasks")
        callbacks = (reply,) if send is None else (reply, send)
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
        self._session = session
        self._reply = reply
        self._send = send
        self._lock = Lock()
        self._wake = Event()
        self._closed = False
        self._worker: Thread | None = None

    @property
    def session(self) -> SessionState:
        """Latest session snapshot, including the last successfully delivered alert."""
        return self._session

    def _tasks(self) -> list[AutomationJob]:
        return [
            job for job in self._store.list_jobs(agent_id=self._agent) if is_heartbeat_task_job(job)
        ]

    def _task(self, key: str) -> AutomationJob | None:
        return next((job for job in self._tasks() if job.declaration_key == key), None)

    def schedule(
        self,
        name: str,
        prompt: str,
        *,
        every: str = DEFAULT_HEARTBEAT_EVERY,
    ) -> AutomationJob:
        """Persist an interval task. Repeating the same declaration keeps its due time."""
        interval = resolve_heartbeat_interval_ms(every)
        if not name.strip() or not prompt.strip() or interval is None:
            raise ValueError("Supply a task name, a prompt and a positive interval")
        name = name.strip()
        key = heartbeat_task_declaration_key(self._agent, name)
        with self._lock:
            if self._closed:
                raise RuntimeError("The heartbeat scheduler is closed")
            now = self._kit._clock()
            job = AutomationJob(
                id=str(uuid4()),
                name=name,
                text=prompt,
                agent_id=self._agent,
                declaration_key=key,
                every_ms=interval,
                created_at_ms=now,
                updated_at_ms=now,
                next_run_at_ms=now + interval,
            )
            try:
                self._store.save_jobs([job], expected_jobs=[(None, job)])
            except AutomationJobConflictError:
                existing = self._task(key)
                if existing is None:
                    raise
                if existing.text != prompt or existing.every_ms != interval:
                    raise ValueError(
                        "Cancel the existing task before changing its definition"
                    ) from None
                job = existing
            self._wake.set()
            return job

    def cancel(self, name: str) -> bool:
        """Remove a saved schedule. A callback already in progress can finish."""
        key = heartbeat_task_declaration_key(self._agent, name.strip())
        with self._lock:
            if self._closed:
                raise RuntimeError("The heartbeat scheduler is closed")
            job = self._task(key)
            while job is not None:
                try:
                    self._store.save_jobs([], remove=[job.id], expected_jobs=[(job, job)])
                except AutomationJobConflictError:
                    # A claim or completion can race cancellation. Never delete a replacement.
                    current = self._task(key)
                    if current is None or current.id != job.id:
                        return False
                    if current == job:
                        raise
                    job = current
                else:
                    self._wake.set()
                    return True
            return False

    def start(self) -> HeartbeatScheduler:
        """Start one background worker and immediately check for overdue tasks."""
        with self._lock:
            if self._closed:
                raise RuntimeError("The heartbeat scheduler is closed")
            if self._worker is None:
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

    def _dispatch(self, run: HeartbeatRun) -> dict[str, str | None]:
        result = run.dispatch(self._reply, send=self._send)
        self._session = result.session
        return {"status": result.status, "reason": result.reason}

    def _run(self) -> None:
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

    def _check(self) -> float:
        tasks = self._tasks()
        now = self._kit._clock()
        delay = _RESCAN_SECONDS
        for job in tasks:
            if self._closed:
                break
            if self._wake.is_set():
                return 0.0
            at = job.next_run_at_ms
            if at is None or not is_job_due(job, at):
                continue
            if at > now:
                delay = min(delay, (at - now) / 1000)
                continue
            # Revalidate under the store lock. A competing worker may have taken this slot.
            try:
                self._kit.run_heartbeat_task(self._session, job.id, self._dispatch)
            except Exception as exc:
                # A stale or unreadable job must not delay the rest of the batch.
                _log.warning("Heartbeat task reservation failed: %s", format_error_message(exc))
                continue
            # A callback can change other schedules or run past the next deadline.
            delay = 0.0
        return delay
