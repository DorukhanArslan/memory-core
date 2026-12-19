"""Convert one configured heartbeat to ordinary jobs in its workspace automation store."""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from memory_remains import heartbeat_ownership as owners
from memory_remains._file_lock import exclusive_file_lock
from memory_remains.automation import (
    AutomationJob,
    FileAutomationStore,
    assert_automation_jobs_can_persist,
    compute_job_next_run_at_ms,
    heartbeat_task_declaration_key,
    is_heartbeat_task_job,
)
from memory_remains.heartbeat_migration import (
    HeartbeatMigrationError,
    HeartbeatMigrationResult,
    _BoundMonitorMigrationStore,
    _converge_task_job,
    _legacy_last_run,
    _validate_tasks,
    analyze_legacy_heartbeat_tasks,
    migrate_heartbeat_md,
)
from memory_remains.heartbeat_scratch import HeartbeatMonitorOwner, apply_heartbeat_scratch_write
from memory_remains.project_name import workspace_state_dir
from memory_remains.session_catalog import normalize_session_agent_id
from memory_remains.session_visibility import SessionVisibilityPolicy

_DEFAULT_PROMPT = (
    "Review your automation scratch checklist and relevant session context. Do not infer or "
    "repeat old tasks from prior conversations. Take useful action only when needed. "
    "Use NO_REPLY when there is nothing to tell the user."
)


def _pending_owner(store: FileAutomationStore, agent_id: str) -> HeartbeatMonitorOwner | None:
    with store._locked() as data:
        job_id = owners.agent_job(data, agent_id)
        if job_id is not None:
            if owners.catalog(data)["owners"][job_id].get("converted"):
                return None
            return owners.active_owner(data, agent_id)
        job_id = str(uuid.uuid4())
        if job_id in owners.catalog(data)["owners"] or any(
            isinstance(row, dict) and row.get("id") == job_id for row in data["jobs"]
        ):
            raise ValueError("Generated heartbeat job ID already exists")
        return store._enroll_heartbeat_monitor_unlocked(
            data, agent_id, job_id, adopt_legacy_scratch=True
        )


def _monitor(
    owner: HeartbeatMonitorOwner, interval_ms: int, seed: str, now: int, enabled: bool
) -> AutomationJob:
    key = SessionVisibilityPolicy().main_session_key(owner.agent_id)
    digest = hashlib.sha256(f"{seed}:{owner.agent_id}".encode()).digest()
    anchor = int.from_bytes(digest[:4], "big") % interval_ms
    job = AutomationJob(
        id=owner.job_id,
        name=f"Proactive check ({owner.agent_id})",
        agent_id=owner.agent_id,
        every_ms=interval_ms,
        anchor_ms=anchor,
        enabled=enabled,
        text="",
        created_at_ms=now,
        updated_at_ms=now,
        session_target=f"session:{key}",
        wake_mode="now",
        options={
            "sessionKey": key,
            "idleOnly": True,
            "delivery": {"mode": "announce", "target": "owner"},
        },
        agent_turn={
            "kind": "agentTurn",
            "message": _DEFAULT_PROMPT,
            "skipIfScratchEmpty": True,
            "timeoutSeconds": min(600, (interval_ms + 999) // 1000),
        },
    )
    return replace(job, next_run_at_ms=compute_job_next_run_at_ms(job, now))


def _converted_prompt(text: str) -> str:
    return re.sub(r"(?<!\w)HEARTBEAT_OK(?!\w)", "NO_REPLY", text)


def _ordinary_task(
    job: AutomationJob, monitor: AutomationJob, payload: dict, now: int
) -> AutomationJob:
    if job.running_at_ms is not None or job.queued_at_ms is not None:
        raise ValueError(f"Heartbeat task {job.id} is in progress")
    prompt = _converted_prompt(job.text)
    turn = {k: v for k, v in monitor.agent_turn.items() if k != "skipIfScratchEmpty"}
    turn.update(message=prompt)
    turn.update({k: v for k, v in payload.items() if k not in {"kind", "text"}})
    options = {
        **job.options,
        **monitor.options,
        "delivery": job.options.get("delivery", monitor.options["delivery"]),
    }
    return replace(
        job,
        text="",
        agent_turn=turn,
        declaration_key=None,
        enabled=job.enabled and monitor.enabled,
        session_target=monitor.session_target,
        wake_mode="now",
        options=options,
        updated_at_ms=now,
    )


def _plan_jobs(rows, monitor, tasks, now, legacy_task_state):
    planned = {monitor.id: monitor}
    positions = {}
    legacy = {}
    declarations = {}
    ids = Counter()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        job_id = row.get("id")
        if isinstance(job_id, str):
            ids[job_id] += 1
        if job_id == monitor.id:
            raise ValueError(f"Heartbeat owner ID {job_id} already has a stored job")
        key = row.get("declarationKey")
        if not isinstance(key, str) or not key.startswith("heartbeat-task:"):
            continue
        declarations.setdefault(key, []).append(row)
        if row.get("agentId", "main") != monitor.agent_id:
            continue
        job = AutomationJob.from_json(row)
        if is_heartbeat_task_job(job):
            if job.id in planned or key in legacy:
                raise ValueError("Duplicate heartbeat task identity")
            legacy[key] = job
            planned[job.id] = _ordinary_task(job, monitor, row["payload"], now)
            positions[job.id] = index
    for item in tasks:
        key = heartbeat_task_declaration_key(
            monitor.agent_id, item.task.name, item.occurrence_index
        )
        if key in declarations:
            if (
                len(declarations[key]) != 1
                or key not in legacy
                or legacy[key].name != item.task.name
            ):
                raise ValueError(
                    f"Heartbeat task {item.task.name!r} collides with another declaration"
                )
            continue
        job = _converge_task_job(
            agent_id=monitor.agent_id,
            validated=item,
            existing=None,
            now_ms=now,
            last_run_at_ms=_legacy_last_run(legacy_task_state, item.task.name),
        )
        if job.id in ids or job.id in planned:
            raise ValueError("Generated heartbeat task ID already exists")
        job = _ordinary_task(job, monitor, {}, now)
        planned[job.id] = replace(job, next_run_at_ms=compute_job_next_run_at_ms(job, now))
    jobs = assert_automation_jobs_can_persist(list(planned.values()))
    if any(ids[job_id] != 1 for job_id in positions):
        raise ValueError("Duplicate stored heartbeat job ID")
    return jobs, positions


def _commit(store, owner, monitor, now, legacy_task_state):
    with store._locked() as data:
        if owners.active_owner(data, owner.agent_id) != owner:
            raise ValueError("Heartbeat monitor changed during migration")
        receipt = owners.catalog(data)["owners"][owner.job_id]
        if receipt.get("converted"):
            return HeartbeatMigrationResult((), ())
        scratch = owners.job_state(data, owner.agent_id, owner.job_id)
        document = analyze_legacy_heartbeat_tasks(
            scratch.scratch.content if scratch.scratch else ""
        )
        tasks = (
            _validate_tasks(document.tasks, document.task_entry_count)
            if document.has_tasks_block
            else []
        )
        rows = data["jobs"]
        jobs, positions = _plan_jobs(rows, monitor, tasks, now, legacy_task_state)
        for job in jobs:
            owners.register_schedule(
                data, job.id, job.options["sessionKey"],
                owner=owner if job.id == owner.job_id else None, converted=True,
            )
            if job.id in positions:
                rows[positions[job.id]] = job.to_json()
            else:
                rows.append(job.to_json())
        if document.has_tasks_block:
            updated, write = apply_heartbeat_scratch_write(
                scratch,
                document.stripped_content,
                expected_revision=scratch.current_revision,
                now_ms=now,
                source_sha256=scratch.scratch.source_sha256,
            )
            if not write.ok:
                raise ValueError("Heartbeat scratch changed during migration")
            owners.put_job_state(data, owner.job_id, updated)
        receipt["converted"] = True
        store._save(data)
        remaining = dict(legacy_task_state or {})
        for item in tasks:
            remaining.pop(item.task.name, None)
        return HeartbeatMigrationResult(
            (f"Converted heartbeat to ordinary automation jobs for {owner.agent_id}.",),
            (),
            tuple(jobs),
            remaining or None,
            remaining != dict(legacy_task_state or {}),
        )


def retire_heartbeat(
    store: FileAutomationStore,
    *,
    agent_id: str = "main",
    interval_ms: int = 1_800_000,
    enabled: bool = True,
    scheduler_seed: str | None = None,
    state_dir: Path | None = None,
    now_ms: int | None = None,
    retain_source: bool = False,
    legacy_task_state: Mapping[str, float] | None = None,
) -> HeartbeatMigrationResult:
    """Import this agent's checklist and transfer its schedule to the owner session.

    Use the host device ID as the scheduler seed to reproduce its monitor phase. Without an
    ID, the state directory supplies a stable seed. Keep a shared file until its last owner
    imports it. An edit or deletion after cutover survives the next call.
    """
    if not agent_id or normalize_session_agent_id(agent_id) != agent_id:
        raise ValueError("Expected a canonical session agent ID")
    owners.bounded_integer(interval_ms, minimum=1, clock=True)
    now = owners.bounded_integer(
        time.time_ns() // 1_000_000 if now_ms is None else now_ms, clock=True
    )
    if type(enabled) is not bool:
        raise TypeError("enabled must be a boolean")
    state = Path(state_dir or workspace_state_dir(store.root)).absolute()
    seed = (scheduler_seed or "").strip() or hashlib.sha256(str(state).encode()).hexdigest()
    changes = ()
    try:
        store.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = store.path.with_name(store.path.name + ".retirement.lock")
        with lock_path.open("a+b") as lock, exclusive_file_lock(lock):
            owner = _pending_owner(store, agent_id)
            if owner is None:
                return HeartbeatMigrationResult((), ())
            imported = migrate_heartbeat_md(
                store.root,
                _BoundMonitorMigrationStore(store, {agent_id: owner}),
                agent_ids=(agent_id,),
                retain_source=retain_source,
                now_ms=now,
                state_dir=state,
            )
            changes = imported.changes
            if imported.warnings:
                return imported
            result = _commit(
                store,
                owner,
                _monitor(owner, interval_ms, seed, now, enabled),
                now,
                legacy_task_state,
            )
            return replace(result, changes=changes + result.changes)
    except (OSError, ValueError, HeartbeatMigrationError) as exc:
        return HeartbeatMigrationResult(changes, (str(exc),))
