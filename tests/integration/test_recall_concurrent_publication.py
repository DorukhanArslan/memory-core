"""A paused recall writer must preserve a peer's update and honor a completed forget."""

import multiprocessing
from unittest.mock import patch

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import recall
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.store import read_recall_store, recall_store_path

NOW = 1797076800000


def record(root, session):
    config = MemoryConfig(workspace_dir=root)
    ledger = MemoryEntryOriginLedger(lambda agent: root / f"{agent}.sqlite")
    line = 1 if session == "first" else 2
    hit = {"source": "memory", "path": "memory/2026-12-12.md", "startLine": line,
           "endLine": line, "snippet": session, "score": 0.9,
           "sessionOrigin": {"agentId": "main", "sessionId": session}}
    recall.record_short_term_recalls(config=config, query=session, results=[hit], now_ms=NOW, origins=ledger)


def pause_after_tombstone_check(root, reached, release):
    read = MemoryEntryOriginLedger.list_session_tombstones

    def paused(*args):
        rows = read(*args)
        reached.set()
        assert release.wait(20)
        return rows

    with patch.object(MemoryEntryOriginLedger, "list_session_tombstones", paused):
        record(root, "first")


def pause_before_publish(root, reached, release):
    write = recall.write_recall_store

    def paused(*args):
        reached.set()
        assert release.wait(20)
        return write(*args)

    with patch.object(recall, "write_recall_store", paused):
        record(root, "first")


def second_action(root, action, started, done):
    started.set()
    ledger = MemoryEntryOriginLedger(lambda agent: root / f"{agent}.sqlite")
    if action == "record":
        record(root, "second")
    elif action == "tombstone":
        ledger.record_session_tombstones("main", ["first"])
    else:
        forget_memory_entries(config=MemoryConfig(workspace_dir=root), agent_id="main",
                              origins=ledger, session_ids=["first"], now_ms=NOW)
    done.set()


@pytest.mark.parametrize("action", ["record", "forget", "tombstone"])
def test_two_processes_settle_recall_and_forget(tmp_path, action):
    ctx = multiprocessing.get_context("spawn")
    reached, release, started, done = (ctx.Event() for _ in range(4))
    pause = pause_after_tombstone_check if action == "tombstone" else pause_before_publish
    first = ctx.Process(target=pause, args=(tmp_path, reached, release))
    second = ctx.Process(target=second_action, args=(tmp_path, action, started, done))
    first.start()
    try:
        assert reached.wait(15)
        second.start()
        assert started.wait(15)
        # Allow the second process to reach storage while the first still has unpublished bytes.
        assert not done.wait(0.5), "A second writer committed before recall publication"
    finally:
        release.set()
        for process in (first, second):
            if process.pid is not None:
                process.join(20)
                if process.is_alive():
                    process.kill()
                    process.join()
    assert (first.exitcode, second.exitcode) == (0, 0)
    if action == "forget":
        record(tmp_path, "first")
    entries = read_recall_store(recall_store_path(tmp_path), NOW)["entries"]
    if action == "tombstone":
        # A direct marker blocks new claims. A full forget also purges earlier rows.
        ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / f"{agent}.sqlite")
        assert [row.session_id for row in ledger.list_session_tombstones("main")] == ["first"]
        record(tmp_path, "first")
        assert read_recall_store(recall_store_path(tmp_path), NOW)["entries"] == entries
        assert [row.session_id for row in ledger.list("main")] == ["first"]
        assert len(entries) == 1
        return
    expected = {"first", "second"} if action == "record" else set()
    assert {entry["snippet"] for entry in entries.values()} == expected
