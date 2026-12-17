"""Opening a 0.2.0 workspace must not start a separate history or lose deletion records."""

from contextlib import closing
import sqlite3

import pytest

from memory_remains import HostKit, Memory, MemoryConfig, SessionState
from memory_remains.automation import FileAutomationStore
from memory_remains.bootstrap import read_workspace_setup_state
from memory_remains.bootstrap.tools_md import tools_md_archive_dir
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.heartbeat_migration import heartbeat_migration_archive_dir
from memory_remains.project_name import LEGACY_PACKAGE_NAME, STATE_DIRNAME
from memory_remains.standing_intents import IntentAudience, StandingIntentStore


def test_reopen_preserves_index_generation_and_forgotten_sessions(tmp_path):
    legacy = tmp_path / ".memory-core"
    index = legacy / "main.sqlite"
    ledger = MemoryEntryOriginLedger(lambda agent: index)
    ledger.record_session_tombstones("main", ["forgotten"])
    Memory.from_workspace(tmp_path, config=MemoryConfig(tmp_path, store_path=index))
    with closing(sqlite3.connect(index)) as db, db:
        db.execute(f"UPDATE {LEGACY_PACKAGE_NAME}_index_sync SET revision=41 WHERE id=1")
        assert db.execute(f"SELECT count(*) FROM {LEGACY_PACKAGE_NAME}_index_sources").fetchone()[0] > 0

    memory = Memory.from_workspace(tmp_path)
    assert memory.store.path == index
    assert memory.store.index_revision() >= 41
    assert memory.store.is_session_forgotten("forgotten")
    memory.curator().add_memory_entry("Atlas", "The Atlas port is 8421.")
    reopened = Memory.from_workspace(tmp_path)
    assert reopened.store.is_session_forgotten("forgotten")
    assert reopened.search("Atlas")["results"][0]["path"] == "MEMORY.md"
    assert MemoryConfig(tmp_path, agent_id="other").resolved_store_path() == legacy / "other.sqlite"
    assert not (tmp_path / STATE_DIRNAME).exists()


def test_setup_reminders_automation_and_archives_use_the_same_existing_directory(tmp_path):
    legacy = tmp_path / ".memory-core"
    legacy.mkdir()
    (legacy / "workspace-state.json").write_text(
        '{"version":1,"setupCompletedAt":"2026-01-01T00:00:00.000Z"}', encoding="utf8"
    )
    old = FileAutomationStore(tmp_path, store_path=legacy / "automation.json")
    old.write_scratch("main", "release checklist", now_ms=10)
    audience = IntentAudience("chat", "alice", "team")
    saved = StandingIntentStore(legacy / "standing-intents.sqlite", "main").create(
        {"description": "Bring the notes.", "triggerKeywords": ["meeting"]}, audience, "s1", 10
    )

    assert read_workspace_setup_state(tmp_path).setup_completed
    kit = HostKit.open(tmp_path, now_ms=lambda: 20)
    session = SessionState.new(session_key="agent:main:chat:direct:alice", session_id="s2")
    listed = kit.dispatch("intent", {"action": "list"}, session=session, intent_audience=audience)
    assert listed["intents"] == [saved]
    assert FileAutomationStore(tmp_path).read_scratch("main").to_json() == old.read_scratch("main").to_json()
    assert tools_md_archive_dir(tmp_path) == legacy / "backups/tools-md-migration"
    assert heartbeat_migration_archive_dir(tmp_path) == legacy / "backups/heartbeat-migration"
    assert not (tmp_path / STATE_DIRNAME).exists()


def test_two_state_directories_are_never_combined_or_silently_selected(tmp_path):
    (tmp_path / ".memory-core").mkdir()
    (tmp_path / STATE_DIRNAME).mkdir()
    with pytest.raises(ValueError, match="Conflicting workspace state"):
        Memory.from_workspace(tmp_path)
    assert not list(tmp_path.glob("**/*.sqlite"))


@pytest.mark.parametrize("directory", [".memory-core", STATE_DIRNAME])
def test_workspace_state_symlinks_cannot_redirect_a_workspace(tmp_path, directory):
    outside = tmp_path / "other-user"
    outside.mkdir()
    (tmp_path / directory).symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic link"):
        Memory.from_workspace(tmp_path)
    assert not list(outside.iterdir())


def test_console_reopens_existing_notebook_and_honors_explicit_overrides(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from demo import LEGACY_NOTEBOOK_DIR_ENV, NOTEBOOK_DIR_ENV
    from demo.app import create_app

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv(LEGACY_NOTEBOOK_DIR_ENV, raising=False)
    monkeypatch.delenv(NOTEBOOK_DIR_ENV, raising=False)
    book = tmp_path / ".memory-core/notebook/personal"
    (book / ".memory-core").mkdir(parents=True)
    with TestClient(create_app()) as client:
        assert client.get("/api/personal/workspace").is_success
    assert (book / ".memory-core/console-history.sqlite").is_file()
    assert not (tmp_path / STATE_DIRNAME).exists()
    assert not (book / STATE_DIRNAME).exists()
    for key, name in ((LEGACY_NOTEBOOK_DIR_ENV, "previous"), (NOTEBOOK_DIR_ENV, "current")):
        monkeypatch.setenv(key, str(tmp_path / name))
        with TestClient(create_app()) as client:
            assert client.get("/api/personal/workspace").is_success
        assert (tmp_path / name / "personal" / STATE_DIRNAME / "main.sqlite").is_file()
