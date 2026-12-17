"""Request the same migrated task before, during and after its first due slot."""

from dataclasses import replace
import json
import os
from pathlib import Path
import shutil

import pytest

from equivalence.harness import _validate_reference
from equivalence.targets.current.compare import PIN, _run_native_suite
from memory_remains.automation import AutomationJob, FileAutomationStore, record_automation_job_run
from memory_remains.heartbeat_retirement import retire_heartbeat

NOW = 2_000_000_000_000
KEY = "agent:main:main"
SOURCE = "Operator checklist.\n\ntasks:\n  - name: inbox\n    interval: 1h\n    prompt: Check inbox\n"


def sdk_snapshot(workspace):
    store = FileAutomationStore(workspace)
    outcome = retire_heartbeat(store, now_ms=NOW)
    assert not outcome.warnings
    task, = [job for job in outcome.jobs if job.name == "inbox"]
    before = store.claim_session_job("main", KEY, task.id, NOW)
    claim = store.claim_session_job("main", KEY, task.id, NOW + 1)
    assert isinstance(claim, AutomationJob)
    other = FileAutomationStore(workspace)
    duplicate = other.claim_session_job("main", KEY, task.id, NOW + 1)
    calls = [claim.options["sessionKey"] + " " + claim.agent_turn["message"]]
    settled = record_automation_job_run(claim, started_at_ms=NOW + 1, status="ok")
    assert other.complete_claimed_job(claim, settled)
    assert not store.complete_claimed_job(claim, settled)
    reopened = FileAutomationStore(workspace)
    after = reopened.claim_session_job("main", KEY, task.id, NOW + 1)
    row, = [job for job in reopened.list_jobs() if job.id == task.id]
    return {"calls": calls, "before": before, "duplicate": duplicate, "after": after,
            "last": row.last_run_at_ms, "next": row.next_run_at_ms, "status": row.runtime_state["lastStatus"]}


@pytest.mark.parametrize("backend", ["sdk", "openclaw"])
def test_migrated_task_runs_once(tmp_path, backend):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "HEARTBEAT.md").write_text(SOURCE)
    if backend == "sdk":
        result = sdk_snapshot(workspace)
    else:
        checkout = os.environ.get("OPENCLAW_ORACLE_REPO")
        if not checkout:
            pytest.skip("Set OPENCLAW_ORACLE_REPO to run the pinned scheduler")
        node = Path(shutil.which("node") or "")
        reference = _validate_reference(Path(checkout), node, PIN)
        assert reference["tree"] == PIN["tree"] and reference["nodeVersion"] == "v" + PIN["releaseNode"]
        (tmp_path / "case.json").write_text(json.dumps({"now": NOW}))
        env = {"HOME": str(tmp_path), "PATH": str(node.parent) + os.pathsep + os.defpath,
               "TZ": "UTC", "DUE_CASE_DIR": str(tmp_path)}
        _run_native_suite(Path(checkout), node, env, "src/cron", Path(__file__).with_name("openclaw_heartbeat_due.probe.ts"),
                          "--pool=forks")
        result = json.loads((tmp_path / "native.json").read_bytes())
    assert result == {"calls": [KEY + " Check inbox"], "before": "not-due", "duplicate": "already-running",
                      "after": "not-due", "last": NOW + 1, "next": NOW + 3_600_001, "status": "ok"}


def test_only_the_registered_session_can_claim_and_settle(tmp_path):
    (tmp_path / "HEARTBEAT.md").write_text(SOURCE)
    store = FileAutomationStore(tmp_path)
    task, = [job for job in retire_heartbeat(store, now_ms=NOW).jobs if job.name == "inbox"]
    assert store.claim_session_job("other", KEY, task.id, NOW + 1) == "not-due"
    assert store.claim_session_job("main", "agent:main:other", task.id, NOW + 1) == "not-due"
    assert not store.complete_claimed_job(task, task)
    claim = store.claim_session_job("main", KEY, task.id, NOW + 1)
    assert not store.complete_claimed_job(claim, replace(claim, agent_id="other"))
    assert store.claim_session_job("main", KEY, task.id, NOW + 1) == "already-running"
