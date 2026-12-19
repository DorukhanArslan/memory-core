"""Keep the Python worker's session jobs separate from other host automations."""

from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

from memory_remains import heartbeat_ownership as owners
from memory_remains.automation import (
    AutomationJob,
    FileAutomationStore,
    assert_automation_jobs_can_persist,
    compute_job_next_run_at_ms,
    is_heartbeat_task_job,
    record_automation_job_run,
)
from memory_remains.heartbeat_policy import defer_admission, defer_missed_jobs
from memory_remains.heartbeat_retirement import _DEFAULT_PROMPT, _converted_prompt, _ordinary_task


class HeartbeatJobs:
    """A session-scoped view of the ordinary jobs and their durable registrations."""

    def __init__(self, store: FileAutomationStore, agent: str, session_key: str):
        self.store = store
        self.agent = agent
        self.key = session_key

    def tasks(self, data=None) -> list[AutomationJob]:
        if data is None:
            data = self.store._load()
        return [
            job
            for job in self.store._load_jobs(data)[0]
            if job.agent_id == self.agent
            and job.session_target == f"session:{self.key}"
            and job.options.get("sessionKey") == self.key
            and job.agent_turn is not None
            and owners.owns_schedule(
                data,
                self.agent,
                job.id,
                self.key,
                monitor=bool(job.agent_turn.get("skipIfScratchEmpty")),
            )
        ]

    def can_deliver(self, claim: AutomationJob) -> bool:
        receipt = claim.runtime_state["runningReceiptId"]
        return any(
            job.id == claim.id
            and job.enabled
            and job.runtime_state.get("runningReceiptId") == receipt
            for job in self.tasks()
        )

    def _create(self, name, prompt, interval, now, *, idle_only, hours=None, monitor=False):
        options = {
            "sessionKey": self.key,
            "idleOnly": idle_only,
            "delivery": {"mode": "announce", "target": "owner"},
        }
        if hours is not None:
            options["activeHours"] = dict(hours)
        payload = {
            "kind": "agentTurn",
            "message": prompt,
        }
        if monitor:
            payload["skipIfScratchEmpty"] = True
        else:
            payload["timeoutSeconds"] = min(600, (interval + 999) // 1000)
        job = AutomationJob(
            id=str(uuid4()),
            name=name,
            text="",
            agent_id=self.agent,
            every_ms=interval,
            anchor_ms=now if monitor else None,
            created_at_ms=now,
            updated_at_ms=now,
            enabled=not monitor,
            session_target=f"session:{self.key}",
            wake_mode="now",
            options=options,
            agent_turn=payload,
            next_run_at_ms=None if monitor else now + interval,
        )
        return assert_automation_jobs_can_persist([job])[0]

    def _register(self, data, job, *, owner=None):
        owners.register_schedule(data, job.id, self.key, owner=owner)
        data["jobs"].append(job.to_json())

    def _upgrade(self, data, now, *, registering: str | None = None):
        # Convert the previous SDK's system events without touching HEARTBEAT.md.
        if self.key not in {f"agent:{self.agent}:main", f"agent:{self.agent}:heartbeat"}:
            return False
        changed = False
        owner = owners.active_owner(data, self.agent)
        for job in self.store._load_jobs(data)[0]:
            if (
                owner
                and job.id == owner.job_id
                and job.agent_id == self.agent
                and job.session_target == f"session:{self.key}"
                and owners.catalog(data)["owners"][job.id].get("converted")
                and job.id not in data.get("heartbeatSchedules", {})
            ):
                owners.register_schedule(data, job.id, self.key, owner=owner, converted=True)
                changed = True
            if job.agent_id != self.agent or not is_heartbeat_task_job(job):
                continue
            if job.running_at_ms is not None or job.queued_at_ms is not None:
                if job.name == registering:
                    raise ValueError("The previous heartbeat task is still in progress")
                continue
            template = self._create(
                job.name,
                job.text,
                job.every_ms or 1_800_000,
                now,
                idle_only=job.options.get("idleOnly", True),
            )
            converted = _ordinary_task(job, template, {}, now)
            self._replace(data, converted)
            owners.register_schedule(data, job.id, self.key, converted=True)
            changed = True
        return changed

    @staticmethod
    def _replace(data, job):
        for index, row in enumerate(data["jobs"]):
            if isinstance(row, dict) and row.get("id") == job.id:
                data["jobs"][index] = job.to_json()
                return
        raise ValueError("Missing scheduled job")

    def setup(self, now: int) -> AutomationJob | None:
        """Create one ambient monitor at setup. Never recreate one after removal."""
        if self.agent != "main" or self.key != "agent:main:main":
            return None
        with self.store._locked() as data:
            configured = data.get("proactiveJobId") or owners.agent_job(data, self.agent)
            if configured:
                return next((job for job in self.tasks(data) if job.id == configured), None)
            monitor = self._create(
                f"Proactive check ({self.agent})",
                _DEFAULT_PROMPT,
                1_800_000,
                now,
                idle_only=True,
                monitor=True,
            )
            if any(job.name == monitor.name for job in self.tasks(data)):
                raise ValueError("A different job already uses the name Proactive check")
            owner = self.store._enroll_heartbeat_monitor_unlocked(
                data, self.agent, monitor.id, adopt_legacy_scratch=True, persist=False
            )
            self._register(data, monitor, owner=owner)
            data["proactiveJobId"] = monitor.id
            self.store._save(data)
            return monitor

    def start(self, now: int) -> None:
        with self.store._locked() as data:
            changed = self._upgrade(data, now)
            if self.store._repair_heartbeat_claims(data, self.agent, now):
                changed = True
            tasks = self.tasks(data)
            for deferred in defer_missed_jobs(tasks, now):
                self._replace(data, deferred)
                changed = True
            if changed:
                self.store._save(data)

    def schedule(self, name, prompt, interval, now, *, idle_only, hours) -> AutomationJob:
        with self.store._locked() as data:
            changed = self._upgrade(data, now, registering=name)
            for job in self.tasks(data):
                if job.name != name:
                    continue
                if data["heartbeatSchedules"][job.id].get("converted"):
                    prompt = _converted_prompt(prompt)
                if (
                    (job.agent_turn or {}).get("message") != prompt
                    or job.every_ms != interval
                    or job.options.get("idleOnly", False) != idle_only
                    or job.options.get("activeHours") != hours
                ):
                    raise ValueError("Cancel the existing task before changing its definition")
                if changed:
                    self.store._save(data)
                return job
            job = self._create(name, prompt, interval, now, idle_only=idle_only, hours=hours)
            self._register(data, job)
            self.store._save(data)
            return job

    def skip_outside_hours(self, job: AutomationJob, now: int) -> None:
        """Consume a recurring slot without starting a run or inheriting a delivery."""
        with self.store._locked() as data:
            if job not in self.tasks(data):
                return
            skipped = record_automation_job_run(job, started_at_ms=now, status="skipped")
            state = skipped.runtime_state
            state.pop("lastDeliveryError", None)
            state.pop("deliverySuppressionReason", None)
            state["lastDelivered"] = False
            if job.options.get("delivery", {}).get("mode") == "announce":
                state["lastDeliveryStatus"] = "not-delivered"
            self.store._append_session_run(
                data,
                replace(job, running_at_ms=now),
                skipped,
                self.key,
                str(uuid4()),
                summary="Outside this automation's active hours",
            )
            self._replace(data, skipped)
            self.store._save(data)

    def defer(
        self, job: AutomationJob, now: int, timezone: str, *, outside_hours: bool = False
    ) -> float:
        """Record at most one retry per snapshot under the same lock as a claim."""
        with self.store._locked() as data:
            if job not in self.tasks(data):
                return 0.0
            deferred = defer_admission(job, now, outside_hours=outside_hours, timezone=timezone)
            self._replace(data, deferred)
            self.store._save(data)
            return (deferred.runtime_state["admissionDeferred"]["retryAtMs"] - now) / 1000

    def update(self, name: str, now: int, *, enabled: bool | None) -> bool:
        """Set enabled state or cancel by name in a single transaction."""
        with self.store._locked() as data:
            self._upgrade(data, now)
            job = next((item for item in self.tasks(data) if item.name == name), None)
            if job is None:
                return False
            if enabled is None:
                data["jobs"] = [
                    row
                    for row in data["jobs"]
                    if not isinstance(row, dict) or row.get("id") != job.id
                ]
                data["heartbeatSchedules"].pop(job.id)
                catalog = owners.catalog(data)
                if job.id in catalog["owners"]:
                    catalog["owners"][job.id]["active"] = False
                    catalog["scratch"].pop(job.id, None)
            elif enabled != job.enabled:
                state = job.runtime_state.copy()
                state.pop("startupCatchupAtMs", None)
                state.pop("admissionDeferred", None)
                changed = replace(job, enabled=enabled, updated_at_ms=now, runtime_state=state)
                due = compute_job_next_run_at_ms(changed, now)
                self._replace(data, replace(changed, next_run_at_ms=due))
            else:
                return True
            self.store._save(data)
            return True
