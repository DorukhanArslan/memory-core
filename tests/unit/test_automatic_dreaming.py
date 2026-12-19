"""The opt-in path uses the real daily note, search, managed phases and SQLite index."""
from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.live import LiveTurnContext, SubjectConsolidation, SubjectMemory

FACT = "Alice prefers morning appointments before breakfast at the Cedar Clinic."
QUERIES = (
    "morning appointments", "Alice prefers", "before breakfast", "Cedar Clinic",
    "Alice appointments", "breakfast appointments", "morning Clinic", "appointments before",
    "Alice Cedar", "Cedar morning", "Alice morning", "Clinic appointments",
)
RECALL = "memory/.dreams/short-term-recall.json"


def _recalls(root: Path):
    entries = json.loads((root / RECALL).read_text())["entries"]
    return sum(item["recallCount"] for item in entries.values())


def test_subject_automatic_search_and_promotion_are_scoped_and_reindexed(tmp_path):
    # Use default embedding selection and the same chat id for both accounts.
    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="alice", dreaming=True) as alice:
        assert SubjectConsolidation(alice).enabled
        assert alice.memory.config.flags is None
        root = alice.memory.workspace.root
        alice.memory.curator().append_daily_note(FACT)
        for query in QUERIES:
            turn = alice.prepare_live_turn(LiveTurnContext("alice", "chat", query))
            assert FACT in turn.memory_context
        assert _recalls(root) == len(QUERIES)
        assert not (root / "DREAMS.md").exists()
        bob = SubjectMemory.open(workspace_dir=tmp_path, subject_id="bob")
        bob.memory.curator().append_daily_note("Bob prefers evening appointments.")
        assert FACT not in bob.prepare_live_turn(
            LiveTurnContext("bob", "chat", "appointments")
        ).memory_context

    alice.close()  # Already drained by context manager.
    assert (root / "MEMORY.md").read_text().count(FACT) == 1
    for phase in ("light", "rem", "deep"):
        assert len(list((root / "memory/dreaming" / phase).glob("*.md"))) == 1
    assert "MEMORY.md" in {r["path"] for r in alice.memory.search("Alice")["results"]}
    assert not (bob.memory.workspace.root / "memory/.dreams").exists()
    assert not (tmp_path / "DREAMS.md").exists()


def test_manual_subject_promotion_does_not_start_automation(tmp_path):
    flags = FeatureFlags(vector_search=False, subject_promotion=True)
    subject = SubjectMemory.open(workspace_dir=tmp_path, subject_id="manual", flags=flags)
    subject.memory.curator().append_daily_note(FACT)
    assert subject.prepare_live_turn(LiveTurnContext("manual", "c", "Cedar")).memory_results
    subject.close()
    assert not (subject.memory.workspace.root / "memory/.dreams").exists()


def test_streaming_earns_only_one_recall_with_shared_config(tmp_path):
    config = MemoryConfig(workspace_dir=tmp_path, flags=FeatureFlags(vector_search=False))

    async def answer(messages):
        yield "Hello"

    async def stream(subject):
        context = LiveTurnContext("alice", "chat", "Cedar")
        return [event.type async for event in subject.stream_live_turn(context, llm=answer)]

    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="alice",
                            config=config, dreaming=True) as subject:
        subject.memory.curator().append_daily_note(FACT)
        assert "live_turn_completed" in asyncio.run(stream(subject))
        assert not config.effective_flags().subject_promotion
        assert _recalls(subject.memory.workspace.root) == 1


def test_saved_summary_alone_runs_in_background_without_close(tmp_path, monkeypatch):
    from memory_remains.consolidation import automatic
    monkeypatch.setattr(automatic, "_BATCH_SECONDS", 0.01)
    finished = threading.Event()
    phases = []

    def observe(event):
        if event["type"] == "memory.dream.completed":
            phases.append((event["phase"], event["outcome"]))
            if event["phase"] == "deep":
                finished.set()

    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="alice", dreaming=True,
                            on_event=observe) as subject:
        result = subject.record_session_summary(
            session_id="chat", transcript="user: " + FACT,
            summary_llm=lambda _: json.dumps({"preferences": [FACT]}),
        )
        assert result.wrote
        assert finished.wait(5)
    assert phases == [(phase, "completed") for phase in ("light", "rem", "deep")]


def test_memory_batches_and_does_not_reschedule_itself(tmp_path):
    events = []
    with Memory.from_workspace(tmp_path, dreaming=True, on_event=events.append) as memory:
        memory.curator().append_daily_note(FACT)
        for query in QUERIES[:3]:
            memory.search(query)
    assert [e["phase"] for e in events if e["type"] == "memory.dream.completed"] == [
        "light", "rem", "deep",
    ]
    assert FACT not in (tmp_path / "MEMORY.md").read_text()


@pytest.mark.parametrize("query", ["nohits", "Cedar"])
def test_empty_and_incognito_search_never_trigger_dreaming(tmp_path, query):
    Memory.from_workspace(tmp_path).curator().append_daily_note(FACT)
    with Memory.from_workspace(tmp_path, dreaming=True) as memory:
        memory.search(query, agent_session_key="agent:main:dashboard:incognito-chat" if query == "Cedar" else None)
    assert not (tmp_path / "memory/.dreams").exists()


def test_promotion_preserves_the_session_index(tmp_path):
    from memory_remains.session_catalog import MemorySessionCatalog

    key = "agent:main:direct:self"
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    catalog.upsert_session(key, {"sessionId": "self", "chatType": "direct"})
    catalog.replace_events("self", [{"type": "message", "id": "hello",
                            "message": {"role": "user", "content": "Saffron tea."}}])

    def visible():
        return memory.search("saffron", corpus="sessions", agent_session_key=key)["results"]

    with Memory.from_workspace(tmp_path, session_catalog=catalog, dreaming=True) as memory:
        memory.curator().append_daily_note(FACT)
        assert visible()
        for query in QUERIES:
            memory.search(query, agent_session_key=key)
    assert FACT in (tmp_path / "MEMORY.md").read_text()
    assert visible()


def test_closing_one_handle_never_flushes_a_sibling_owner(tmp_path):
    first, second = [], []
    with Memory.from_workspace(tmp_path, dreaming=True, on_event=first.append) as one:
        one.curator().append_daily_note(FACT)
        with Memory.from_workspace(tmp_path, dreaming=True, on_event=second.append) as two:
            two.search("Cedar")
        assert not first
        assert [e["phase"] for e in second if "phase" in e] == ["light", "rem", "deep"]
    assert [e["phase"] for e in first if "phase" in e] == ["light", "rem", "deep"]


def test_automatic_observers_run_outside_workspace_lock(tmp_path):
    from memory_remains.consolidation.store import workspace_lock_held
    lock_states = []
    with Memory.from_workspace(tmp_path, dreaming=True, on_event=lambda event: lock_states.append(
        (event["type"], workspace_lock_held(tmp_path))
    )) as memory:
        memory.curator().append_daily_note(FACT)
        memory.search("Cedar")
        assert lock_states == [("memory.recall.recorded", False)]
    assert not any(held for _, held in lock_states)


def test_private_live_context_does_not_record_a_hit(tmp_path):
    root = tmp_path / "subjects" / "alice"
    Memory.from_workspace(root).curator().append_daily_note(FACT)
    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="alice", dreaming=True) as alice:
        ctx = LiveTurnContext("alice", "agent:main:dashboard:incognito-chat", "Cedar")
        assert alice.prepare_live_turn(ctx).memory_results
    assert not (root / RECALL).exists()


def test_bad_report_path_is_local_and_not_logged_with_user_id(tmp_path, caplog):
    broken = tmp_path / "customer-123"
    events = []
    with Memory.from_workspace(broken, dreaming=True, on_event=events.append) as memory:
        reports = broken / "memory/dreaming"
        reports.mkdir()
        (reports / "rem").write_text("occupied")
        memory.curator().append_daily_note(FACT)
    assert ("rem", "failed") in [(e["phase"], e["outcome"]) for e in events
                                  if e["type"] == "memory.dream.completed"]
    assert FACT not in caplog.text and "customer-123" not in caplog.text
    events.clear()
    with Memory.from_workspace(tmp_path / "healthy", dreaming=True, on_event=events.append) as memory:
        memory.curator().append_daily_note(FACT)
    assert [e["phase"] for e in events if "phase" in e] == ["light", "rem", "deep"]


def test_writes_during_completion_get_another_cycle(tmp_path, monkeypatch):
    from memory_remains.consolidation import automatic
    monkeypatch.setattr(automatic, "_BATCH_SECONDS", 0.01)
    phases = []
    resubmitted = threading.Event()

    def observe(event):
        if event["type"] == "memory.dream.completed":
            phases.append(event["phase"])
            if event["phase"] == "deep" and not resubmitted.is_set():
                memory.curator().append_daily_note("Call the clinic next Friday.")
                resubmitted.set()

    with Memory.from_workspace(tmp_path, dreaming=True, on_event=observe) as memory:
        memory.curator().append_daily_note(FACT)
        assert resubmitted.wait(5)
    assert phases == ["light", "rem", "deep"] * 2
