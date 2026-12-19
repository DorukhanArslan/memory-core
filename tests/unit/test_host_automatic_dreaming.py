"""Host-owned automatic dreaming uses the normal tool and curated write paths."""

import pytest

from memory_remains import HostKit, SessionState, TurnUsage
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.consolidation.store import read_recall_store, recall_store_path
from memory_remains.host.managed_session import ManagedHostSession
from memory_remains.session_catalog import MemorySessionCatalog


NOW = 1_790_375_400_000  # 2026-09-25 22:30 UTC, next day in Istanbul
DAY = "2026-09-26"
FACT = "The cobalt archive stores the approved kestrel inventory for winter."
SESSION = SessionState.new(session_key="agent:main:main", session_id="chat")


def _seed(root):
    (root / "memory").mkdir()
    (root / "memory" / f"{DAY}.md").write_text(f"- {FACT}\n", encoding="utf-8")


def _open(root, events, **options):
    return HostKit.open(root, now_ms=lambda: NOW, timezone="Europe/Istanbul",
                        on_event=events.append, **options)


def _search(kit, session=SESSION):
    reply = kit.dispatch("memory_search", {"query": "kestrel", "minScore": 0}, session=session)
    assert reply["results"][0]["path"] == f"memory/{DAY}.md"


def _assert_phases(events):
    assert [(e["phase"], e["outcome"]) for e in events if e["type"] == "memory.dream.completed"] == [
        ("light", "completed"), ("rem", "completed"), ("deep", "completed"),
    ]


def test_host_search_records_once_and_runs_all_phases_on_its_own_clock(tmp_path):
    _seed(tmp_path)
    events = []
    with _open(tmp_path, events, dreaming=True) as kit:
        _search(kit)

    recalled = [e for e in events if e["type"] == "memory.recall.recorded" and e["query"] == "kestrel"]
    assert len(recalled) == 1
    entries = read_recall_store(recall_store_path(tmp_path), NOW)["entries"]
    assert sum(entry["recallCount"] for entry in entries.values()) == 1
    _assert_phases(events)
    for phase in ("light", "rem"):
        assert (tmp_path / "memory" / "dreaming" / phase / f"{DAY}.md").is_file()


def test_host_daily_note_tool_runs_phases_without_a_search(tmp_path):
    events = []
    kit = _open(tmp_path, events, dreaming=True)
    try:
        result = kit.dispatch("append_daily_note", {"text": FACT}, session=SESSION)
        assert result["action"] == "appended"
    finally:
        kit.close()
    _assert_phases(events)


@pytest.mark.parametrize("forced", [True, False])
def test_flush_append_runs_phases_with_the_host_provenance_ledger(tmp_path, forced):
    events = []
    ledger = MemoryArtifactProvenanceStore(tmp_path / "provenance.sqlite")
    with _open(tmp_path, events, dreaming=True, artifact_provenance=ledger) as kit:
        if forced:
            flush = kit.request_flush(SESSION, transcript=())
        else:
            flush = kit.after_turn(SESSION, transcript=(), usage=TurnUsage(176_000, 10)).flush
        assert flush is not None
        payload = flush.dispatch("write", {"path": flush.target, "content": f"- {FACT}\n"})
        assert payload["action"] == "appended" and "afterWriteError" not in payload
        assert flush.complete(SESSION).wrote
    _assert_phases(events)
    # Native maintenance appends are untrusted and must stay out of the report.
    assert (tmp_path / "memory" / "dreaming" / "light" / f"{DAY}.md").exists() is forced


@pytest.mark.parametrize("session", [
    SessionState.new(session_key="agent:main:dashboard:incognito-private", session_id="private"),
    SessionState(session_key=SESSION.session_key, session_id="private", entry={"incognito": True}),
])
def test_incognito_search_does_not_record_or_schedule_dreaming(tmp_path, session):
    _seed(tmp_path)
    events = []
    with _open(tmp_path, events, dreaming=True) as kit:
        _search(kit, session)
    assert not events
    assert not recall_store_path(tmp_path).exists()


def test_legacy_dreaming_enabled_only_records_recalls(tmp_path):
    _seed(tmp_path)
    events = []
    with _open(tmp_path, events, dreaming_enabled=True) as kit:
        _search(kit)
    assert [e["type"] for e in events] == ["memory.recall.recorded"]


def test_managed_owner_drains_dreaming_before_closing_its_store(tmp_path):
    events = []
    owner = ManagedHostSession.open(
        tmp_path / "workspace", catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite"),
        dreaming=True, now_ms=lambda: NOW, on_event=lambda event: events.append((event, owner.store.closed)),
    )
    try:
        assert owner.kit.curator.append_daily_note(FACT).changed
    finally:
        owner.close()
    assert owner.store.closed
    assert not any(closed for _, closed in events)
    _assert_phases([event for event, _ in events])


def test_session_reset_only_schedules_for_a_saved_note(tmp_path):
    events = []
    with _open(tmp_path, events, dreaming=True) as kit:
        session = kit.on_new_session(
            SESSION, session_id="next", command="reset", transcript=[{"role": "user", "content": FACT}],
        )
        assert session.saved is not None
    _assert_phases(events)

    private = SessionState.new(session_key="agent:main:dashboard:incognito-temp", session_id="private")
    events.clear()
    with _open(tmp_path, events, dreaming=True) as kit:
        session = kit.on_new_session(private, session_id="next", command="new", transcript=[])
        assert session.saved is None
    assert not events
