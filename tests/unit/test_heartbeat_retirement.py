"""Check migration retries, declaration collisions and independent operator state."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import sys

import pytest

from memory_remains.automation import (
    AutomationJob,
    FileAutomationStore,
    heartbeat_task_declaration_key,
)
from memory_remains.heartbeat_migration import migrate_heartbeat_md, migrate_heartbeat_tasks
from memory_remains.heartbeat_retirement import retire_heartbeat

NOW = 2_000_000_000_000
SOURCE = "Keep this note.\n\ntasks:\n  - name: inbox\n    interval: 1h\n    prompt: Check inbox\n"


def test_convert_existing_disabled_task_and_preserve_its_slot(tmp_path):
    store = FileAutomationStore(tmp_path)
    (tmp_path / "HEARTBEAT.md").write_text(SOURCE)
    assert not migrate_heartbeat_md(tmp_path, store, now_ms=NOW).warnings
    (task,) = migrate_heartbeat_tasks(store, now_ms=NOW).jobs
    old = replace(
        task,
        enabled=False,
        text="ÜHEARTBEAT_OK: HEARTBEAT_OK!",
        options={"delivery": {"mode": "none"}},
        queued_at_ms=NOW,
    )
    store.save_jobs([old])
    assert retire_heartbeat(store, now_ms=NOW + 10).warnings
    assert store.list_jobs() == [old]
    store.save_jobs([replace(old, queued_at_ms=None)])
    result = retire_heartbeat(store, now_ms=NOW + 20)
    assert not result.warnings
    (converted,) = [job for job in result.jobs if job.id == old.id]
    assert converted.agent_turn["message"] == "ÜHEARTBEAT_OK: NO_REPLY!"
    assert converted.options["delivery"] == {"mode": "none"}
    assert not converted.enabled and converted.declaration_key is None
    assert (converted.anchor_ms, converted.next_run_at_ms) == (old.anchor_ms, old.next_run_at_ms)


def test_foreign_declaration_cannot_be_adopted(tmp_path):
    store = FileAutomationStore(tmp_path)
    (tmp_path / "HEARTBEAT.md").write_text(SOURCE)
    other = AutomationJob(
        id="foreign",
        agent_id="other",
        name="inbox",
        every_ms=30,
        text="private",
        declaration_key=heartbeat_task_declaration_key("main", "inbox"),
    )
    store.save_jobs([other])
    result = retire_heartbeat(store, now_ms=NOW)
    assert result.warnings and "collides" in result.warnings[0]
    assert store.list_jobs() == [other]
    assert store.read_scratch("main").scratch.content == SOURCE
    store.save_jobs([], remove=[other.id])
    result = retire_heartbeat(store, now_ms=NOW + 1)
    assert not result.warnings and len(result.jobs) == 2


def test_failed_commit_reopens_with_unstripped_scratch(tmp_path, monkeypatch):
    store = FileAutomationStore(tmp_path)
    (tmp_path / "HEARTBEAT.md").write_text(SOURCE)
    persist = store._save

    def fail(data):
        if data["jobs"]:
            raise OSError("Interrupted store write")
        persist(data)

    monkeypatch.setattr(store, "_save", fail)
    result = retire_heartbeat(store, now_ms=NOW)
    assert result.warnings == ("Interrupted store write",)
    reopened = FileAutomationStore(tmp_path)
    assert reopened.read_scratch("main").scratch.content == SOURCE
    assert reopened.list_jobs() == []
    result = retire_heartbeat(reopened, now_ms=NOW + 1, enabled=False)
    assert not result.warnings and len(result.jobs) == 2
    assert all(not job.enabled and job.next_run_at_ms is None for job in result.jobs)
    assert reopened.read_scratch("main").scratch.content == "Keep this note.\n\n"


def test_deleted_owner_leaves_new_source_and_other_agent_alone(tmp_path):
    store = FileAutomationStore(tmp_path)
    (monitor,) = retire_heartbeat(store, agent_id="one", now_ms=NOW).jobs
    (other,) = retire_heartbeat(store, agent_id="two", now_ms=NOW).jobs
    store.save_jobs([], remove=[monitor.id])
    source = tmp_path / "HEARTBEAT.md"
    source.write_text("Different private checklist.\n")
    assert not retire_heartbeat(
        FileAutomationStore(tmp_path), agent_id="one", now_ms=NOW + 1
    ).changes
    assert source.read_text() == "Different private checklist.\n"
    assert store.list_jobs() == [other]
    assert store.read_scratch("two").scratch is None


@pytest.mark.parametrize("agent_id", [" One ", "one:main", ""])
def test_ambiguous_session_id_is_rejected_before_any_write(tmp_path, agent_id):
    store = FileAutomationStore(tmp_path)
    with pytest.raises(ValueError, match="canonical"):
        retire_heartbeat(store, agent_id=agent_id)
    assert list(tmp_path.iterdir()) == []

def test_concurrent_repair_command_schedules_each_task_once(tmp_path, monkeypatch):
    from memory_remains.heartbeat_repair import main

    store = FileAutomationStore(tmp_path)
    source = tmp_path / "HEARTBEAT.md"
    source.write_text(SOURCE)
    monkeypatch.setattr(sys, "argv", ["repair", str(tmp_path), "--store-path", str(store.path), "--retire"])
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: main(), range(2)))
    assert results == [0, 0]
    assert len(store.list_jobs()) == 2
    assert {job.agent_turn["kind"] for job in store.list_jobs()} == {"agentTurn"}
    assert store.read_scratch("main").current_revision == 2
