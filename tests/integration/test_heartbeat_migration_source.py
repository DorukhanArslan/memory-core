"""Observe the saved monitor, task and scratch on the same Doctor input."""

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import shutil
from uuid import UUID

import pytest

from equivalence.harness import _validate_reference
from equivalence.targets.current.compare import PIN, _run_native_suite
from memory_remains.automation import FileAutomationStore
from memory_remains.heartbeat_retirement import retire_heartbeat

NOW = 2_000_000_000_000
TASK = "inbox"
CHECKLIST = "Operator checklist.\n\n"
SOURCE = CHECKLIST + "tasks:\n  - name: inbox\n    interval: 1h\n    prompt: Check inbox\n"


def sdk_snapshot(root, interval_ms):
    workspace = root / "workspace"
    store = FileAutomationStore(workspace)
    assert not retire_heartbeat(store, interval_ms=interval_ms, now_ms=NOW, state_dir=root / "state").warnings
    jobs = store.list_jobs()
    saved = store.read_heartbeat_monitor_scratch("main")
    assert not retire_heartbeat(store, now_ms=NOW + 10, state_dir=root / "state").changes
    reopened = FileAutomationStore(workspace)
    assert reopened.list_jobs() == jobs
    assert reopened.read_heartbeat_monitor_scratch("main") == saved
    scratch = saved.state.scratch
    task, = [job.to_json() for job in jobs if job.name == TASK]
    monitor = next((job.to_json() for job in jobs if job.id == saved.owner.job_id), None)
    pending = [replace(job, queued_at_ms=NOW + 1, next_run_at_ms=NOW + 1)
               if job.id == saved.owner.job_id else job for job in jobs]
    reopened.save_jobs(pending)
    assert not retire_heartbeat(FileAutomationStore(workspace), now_ms=NOW + 15).changes
    assert FileAutomationStore(workspace).list_jobs() == pending
    updated = [replace(job, name="Edited " + job.name, enabled=False, next_run_at_ms=None) for job in jobs]
    reopened.save_jobs(updated)
    assert not retire_heartbeat(reopened, now_ms=NOW + 20).changes
    assert FileAutomationStore(workspace).list_jobs() == updated
    reopened.save_jobs([], remove=[job.id for job in jobs])
    assert not retire_heartbeat(FileAutomationStore(workspace), now_ms=NOW + 30).changes
    assert FileAutomationStore(workspace).list_jobs() == []
    return {"task": task, "monitor": monitor, "scratch": {
        "content": scratch.content, "revision": scratch.revision,
        "sourceSha256": scratch.source_sha256, "updatedAtMs": scratch.updated_at_ms,
    }}


def openclaw_snapshot(root):
    checkout = os.environ.get("OPENCLAW_ORACLE_REPO")
    if not checkout:
        pytest.skip("Set OPENCLAW_ORACLE_REPO to run the pinned OpenClaw checks")
    node = Path(shutil.which("node") or "")
    reference = _validate_reference(Path(checkout), node, PIN)
    assert reference["tree"] == PIN["tree"] and reference["nodeVersion"] == "v" + PIN["releaseNode"]
    env = {"HOME": str(root), "PATH": str(node.parent) + os.pathsep + os.defpath, "TZ": "UTC",
           "HEARTBEAT_CASE_DIR": str(root)}
    _run_native_suite(Path(checkout), node, env, "src/commands",
                      Path(__file__).with_name("openclaw_heartbeat_migration.probe.ts"), "--pool=forks")
    return json.loads((root / "openclaw.json").read_bytes())


@pytest.mark.parametrize("backend", ["sdk", "openclaw"])
@pytest.mark.parametrize("minutes", [7, 30])
def test_migrated_job_and_scratch(tmp_path, backend, minutes):
    interval_ms = minutes * 60_000
    (tmp_path / "case.json").write_text(json.dumps({"task": TASK, "now": NOW, "minutes": minutes}))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "HEARTBEAT.md"
    source.write_bytes(SOURCE.encode())
    result = sdk_snapshot(tmp_path, interval_ms) if backend == "sdk" else openclaw_snapshot(tmp_path)
    assert not source.exists()
    task = result["task"]
    assert UUID(task["id"]).version == 4
    assert task["enabled"] and task["agentId"] == "main"
    assert task["schedule"] == {"kind": "every", "everyMs": 3_600_000, "anchorMs": NOW + 1}
    assert task["state"] == {"nextRunAtMs": NOW + 1}
    assert result["scratch"] == {"content": CHECKLIST, "revision": 2, "updatedAtMs": NOW,
                                 "sourceSha256": hashlib.sha256(SOURCE.encode()).hexdigest()}
    monitor = result["monitor"]
    assert UUID(monitor["id"]).version == 4 and monitor["id"] != task["id"]
    assert "declarationKey" not in task and "declarationKey" not in monitor
    seed = hashlib.sha256(str(tmp_path / "state").encode()).hexdigest()
    phase = int.from_bytes(hashlib.sha256((seed + ":main").encode()).digest()[:4], "big") % interval_ms
    assert monitor["schedule"] == {"kind": "every", "everyMs": interval_ms, "anchorMs": phase}
    assert monitor["state"] == {"nextRunAtMs": NOW + interval_ms - (NOW - phase) % interval_ms}
    assert monitor["payload"]["skipIfScratchEmpty"] and monitor["payload"]["timeoutSeconds"] == min(600, minutes * 60)
    assert task["payload"] == {"kind": "agentTurn", "message": "Check inbox", "timeoutSeconds": min(600, minutes * 60)}
    for job in (monitor, task):
        assert (job["sessionTarget"], job["sessionKey"], job["wakeMode"]) == (
            "session:agent:main:main", "agent:main:main", "now",
        )
        assert job["idleOnly"] and job["delivery"] == {"mode": "announce", "target": "owner"}
