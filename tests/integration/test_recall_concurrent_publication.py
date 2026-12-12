"""A paused recall writer must preserve a peer's update and honor a completed forget."""

import multiprocessing
from unittest.mock import patch

import pytest

from memory_core import MemoryConfig
from memory_core.consolidation import recall
from memory_core.consolidation.forget import forget_memory_entries
from memory_core.consolidation.origins import MemoryEntryOriginLedger
from memory_core.consolidation.store import read_recall_store, recall_store_path

NOW = 1797076800000


def record(root, session):
    config = MemoryConfig(workspace_dir=root)
    ledger = MemoryEntryOriginLedger(lambda agent: root / f"{agent}.sqlite")
    line = 1 if session == "first" else 2
    hit = {"source": "memory", "path": "memory/2026-12-12.md", "startLine": line,
           "endLine": line, "snippet": session, "score": 0.9,
           "sessionOrigin": {"agentId": "main", "sessionId": session}}
    recall.record_short_term_recalls(config=config, query=session, results=[hit], now_ms=NOW, origins=ledger)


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
    if action == "record":
        record(root, "second")
    else:
        ledger = MemoryEntryOriginLedger(lambda agent: root / f"{agent}.sqlite")
        forget_memory_entries(config=MemoryConfig(workspace_dir=root), agent_id="main",
                              origins=ledger, session_ids=["first"], now_ms=NOW)
    done.set()


@pytest.mark.parametrize("action", ["record", "forget"])
def test_two_processes_settle_recall_and_forget(tmp_path, action):
    ctx = multiprocessing.get_context("spawn")
    reached, release, started, done = (ctx.Event() for _ in range(4))
    first = ctx.Process(target=pause_before_publish, args=(tmp_path, reached, release))
    second = ctx.Process(target=second_action, args=(tmp_path, action, started, done))
    first.start()
    try:
        assert reached.wait(15)
        second.start()
        assert started.wait(15)
        # Allow the second process to reach storage while the first still has unpublished bytes.
        done.wait(0.5)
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
    expected = {"first", "second"} if action == "record" else set()
    assert {entry["snippet"] for entry in entries.values()} == expected
