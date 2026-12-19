"""One heartbeat run a host's scheduler started.

``HostKit.heartbeat_prompt`` returns a :class:`HeartbeatRun`: the turn (or its skip reason),
the due jobs whose tasks it carries, the other due jobs (the host's to run) and the context of
the model call. :meth:`HeartbeatRun.complete` reads the reply (``decide_heartbeat_reply``),
records the runs of the jobs in the turn and the session's token snapshot. Heartbeat runs never
decide a memory flush (upstream skips session maintenance for heartbeats).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from inspect import isasyncgen, isawaitable, iscoroutine, isgenerator
from typing import TYPE_CHECKING, Any, Literal

from memory_remains.automation import AutomationJob, AutomationStore, record_automation_job_run
from memory_remains.heartbeat import (
    HeartbeatReplyDecision, HeartbeatTurn, decide_automation_heartbeat_reply, decide_heartbeat_reply,
)
from memory_remains.heartbeat_scratch import HeartbeatMonitorOwner, HeartbeatScratchWrite
from memory_remains.host.session import SessionState, TurnUsage, apply_turn_usage

if TYPE_CHECKING:
    from memory_remains.host.kit import TurnContext


@dataclass(frozen=True)
class ScheduledHeartbeatWake:
    """The input a recurring heartbeat task hands to its host's runner."""

    job: AutomationJob

    @property
    def reason(self) -> str:
        return f"heartbeat-task:{self.job.id}"

    def to_json(self) -> dict[str, Any]:
        prompt = (self.job.agent_turn or {}).get("message", self.job.text)
        return {
            "source": "interval",
            "intent": "task",
            "reason": self.reason,
            "agentId": self.job.agent_id,
            "tasks": [{"jobId": self.job.id, "name": self.job.name, "prompt": prompt}],
        }


@dataclass(frozen=True)
class HeartbeatOutcome:
    """The session after the run, the reply decision, the job runs recorded and the transcript.

    ``transcript`` is what the host records: the heartbeat row and the raw reply, which the
    session corpus filter drops again. The host delivers ``decision.text`` only when
    ``decision.deliver``.
    """

    session: SessionState
    decision: HeartbeatReplyDecision
    jobs_recorded: tuple[AutomationJob, ...]
    transcript: tuple[dict[str, str], ...]


@dataclass(frozen=True)
class HeartbeatDispatch:
    """One finished host turn and the queue occurrences the host may retire."""

    status: Literal["ran", "skipped", "failed"]
    reason: str | None
    disposition: str
    session: SessionState
    consumed_event_ids: tuple[str, ...] = ()
    outcome: HeartbeatOutcome | None = None


def _require_sync(value: object) -> None:
    # A synchronous wrapper may still return a coroutine. Never mark that as sent.
    if isawaitable(value) or isasyncgen(value) or isgenerator(value):
        if iscoroutine(value) or isgenerator(value):
            value.close()
        raise TypeError("Heartbeat callbacks must complete synchronously")


class HeartbeatRun:
    """A prepared heartbeat turn; ``context`` is ``None`` when it is skipped (no model call)."""

    def __init__(
        self,
        *,
        session: SessionState,
        turn: HeartbeatTurn,
        jobs: tuple[AutomationJob, ...],
        host_jobs: tuple[AutomationJob, ...],
        context: TurnContext | None,
        transcript_prompt: str,
        started_at_ms: int,
        store: AutomationStore,
        agent_id: str,
        scratch_owner: HeartbeatMonitorOwner | None = None,
        scratch_revision: int = 0,
        owned_scratch: bool = False,
        scheduled_wake: ScheduledHeartbeatWake | None = None,
    ) -> None:
        self.session = session
        self.turn = turn
        self.jobs = jobs
        self.host_jobs = host_jobs
        self.context = context
        self.transcript_prompt = transcript_prompt
        self.started_at_ms = started_at_ms
        self._store = store
        self._agent_id = agent_id
        self._completed = False
        self.delivered: bool | None = None
        self.scratch_owner = scratch_owner
        self._scratch_revision = scratch_revision
        self._owned_scratch = owned_scratch
        self.scheduled_wake = scheduled_wake

    def write_scratch(self, content: str | None, *, now_ms: int | None = None) -> HeartbeatScratchWrite:
        """Write through the exact monitor captured when this run was prepared.

        A host may persist a checklist update produced by this heartbeat. Job
        deletion/replacement, generation reuse and concurrent scratch edits are
        checked by the real store in one transaction. This never enrolls a job
        or starts a scheduler; legacy custom stores keep their per-agent API.
        """
        if self.scratch_owner is not None:
            result = self._store.write_job_scratch(  # type: ignore[attr-defined]
                self._agent_id, self.scratch_owner.job_id, content,
                expected_revision=self._scratch_revision,
                expected_owner_generation=self.scratch_owner.generation,
                now_ms=self.started_at_ms if now_ms is None else now_ms,
            )
        elif self._owned_scratch or getattr(self._store, "heartbeat_ownership_enabled", False):
            raise RuntimeError("the heartbeat run has no captured monitor owner")
        else:
            result = self._store.write_scratch(self._agent_id, content,
                expected_revision=self._scratch_revision,
                now_ms=self.started_at_ms if now_ms is None else now_ms)
        if result.ok:
            self._scratch_revision = result.current_revision
        return result

    @property
    def _ordinary(self) -> bool:
        return self.scheduled_wake is not None and self.scheduled_wake.job.agent_turn is not None

    def _decision(self, text: str | None, prefix: str | None) -> HeartbeatReplyDecision:
        if self._ordinary:
            return decide_automation_heartbeat_reply(text)
        return decide_heartbeat_reply(text, response_prefix=prefix)

    def complete(
        self,
        reply: str | None,
        *,
        usage: TurnUsage | None = None,
        response_prefix: str | None = None,
        ended_at_ms: int | None = None,
    ) -> HeartbeatOutcome:
        """Read the reply and record the run (``RuntimeError`` for a second call).

        For a reserved task, HostKit settles the reservation after the callback returns.
        Otherwise, the jobs are re-read first: a job the host edited or removed while the run was in flight
        (no longer equal to the copy the run loaded) is neither written back nor brought back.
        The others get ``record_automation_job_run`` from ``started_at_ms`` to ``ended_at_ms``
        (default: the start) in one ``save_jobs`` call. A failed model call is not completed:
        its jobs stay due.
        """
        if self._completed:
            raise RuntimeError("the heartbeat run is already completed")
        self._completed = True
        decision = self._decision(reply, response_prefix)
        return self._record(reply, decision, self.session, usage, ended_at_ms)

    def dispatch(
        self,
        reply: Callable[[HeartbeatRun], str | None],
        *,
        send: Callable[[str], object] | None = None,
        response_prefix: str | None = None,
        usage: TurnUsage | None = None,
        ended_at_ms: int | None = None,
    ) -> HeartbeatDispatch:
        """Run the host's model only when admitted and settle a text-only reply.

        Ordinary scheduled jobs can repeat alerts. Only legacy turns keep duplicate-alert
        fields on a successful send. The caller persists that
        session and removes the returned event IDs, leaving later arrivals intact. Model and
        transport failures leave the selected event occurrences available for retry.
        """
        from memory_remains.bootstrap._js import js_trim
        from memory_remains.tools.common import format_error_message

        if self._completed:
            raise RuntimeError("the heartbeat run is already completed")
        self._completed = True
        if self.turn.skip_reason:
            return HeartbeatDispatch("skipped", self.turn.skip_reason, "skipped", self.session)
        session = self.session
        try:
            text = reply(self)
            _require_sync(text)
            if text is not None and not isinstance(text, str):
                raise TypeError("A heartbeat reply must be text or None")
            decision = self._decision(text, response_prefix)
            if decision.deliver:
                previous = session.entry.get("lastHeartbeatText")
                previous_at = session.entry.get("lastHeartbeatSentAt")
                if (not self._ordinary and isinstance(previous, str) and js_trim(previous) == js_trim(decision.text)
                        and (type(previous_at) is int or type(previous_at) is float)
                        and 0 <= self.started_at_ms - previous_at < 86_400_000):
                    disposition = "duplicate"
                elif send is None:
                    disposition = "target-none"
                else:
                    self.delivered = False
                    _require_sync(send(decision.text))
                    self.delivered = True
                    disposition = "delivered"
                    if not self._ordinary:
                        session = replace(session, entry={**session.entry, "lastHeartbeatText": decision.text,
                                                         "lastHeartbeatSentAt": self.started_at_ms})
            else:
                disposition = "quiet"
        except Exception as error:
            return HeartbeatDispatch("failed", format_error_message(error), "failed", session)
        result = self._record(text, decision, session, usage, ended_at_ms)
        return HeartbeatDispatch("ran", None, disposition, result.session, self.turn.selected_event_ids, result)

    def _record_jobs(self, ended_at_ms: int | None) -> tuple[AutomationJob, ...]:
        # Only the reservation owner can release its receipt and advance the schedule.
        if self.scheduled_wake and self.scheduled_wake.job.running_at_ms is not None:
            return ()
        current = {job.id: job for job in self._store.list_jobs(agent_id=self._agent_id)}
        recorded = tuple(
            record_automation_job_run(
                job, started_at_ms=self.started_at_ms, ended_at_ms=ended_at_ms, delivered=self.delivered
            )
            for job in self.jobs
            if current.get(job.id) == job
        )
        if recorded:
            self._store.save_jobs(recorded)
        return recorded

    def _record(self, reply, decision, session, usage, ended_at_ms) -> HeartbeatOutcome:
        recorded = self._record_jobs(ended_at_ms)
        return HeartbeatOutcome(
            # A skipped run made no model call, so it has no usage to record.
            session=session if self.context is None else apply_turn_usage(session, usage),
            decision=decision,
            jobs_recorded=recorded,
            transcript=(
                {"role": "user", "content": self.transcript_prompt},
                {"role": "assistant", "content": reply or ""},
            ),
        )
