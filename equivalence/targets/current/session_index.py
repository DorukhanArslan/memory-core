"""Read the published keyword index after the managed host receives transcript changes."""

from contextlib import closing
import json
import multiprocessing
from pathlib import Path
import sched
import sqlite3
import sys
from types import SimpleNamespace

from memory_remains import FeatureFlags, MemoryConfig
from memory_remains.host.managed_session import ManagedHostSession
from memory_remains.session_catalog import MemorySessionCatalog


class Clock:
    def __init__(self):
        self.ms = 0
        self.queue = sched.scheduler(lambda: self.ms, lambda _: None)

    def schedule(self, seconds, callback):
        event = self.queue.enter(round(seconds * 1000), 1, callback)

        return SimpleNamespace(cancel=lambda: self.queue.cancel(event))

    def advance(self, ms):
        self.ms = ms
        self.queue.run(blocking=False)


def append_offline(catalog_path, identifier, key, word):
    catalog = MemorySessionCatalog(catalog_path)
    catalog.append_message(identifier, {"role": "user", "content": word}, session_key=key)


def observe(directory, fixture):
    root = directory / "background-workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text(fixture["memoryNote"])
    index = directory / "session-search.sqlite"
    clock = Clock()
    catalog = MemorySessionCatalog(directory / "background-catalog.sqlite")

    def key(identifier):
        return "agent:main:dm:" + identifier

    for row in (fixture["first"], fixture["second"]):
        catalog.upsert_session(key(row["id"]), {"sessionId": row["id"], "updatedAt": 1})
    config = MemoryConfig(root, store_path=index, flags=FeatureFlags(vector_search=False))

    def open_owner():
        return ManagedHostSession.open(
            root, catalog=catalog, config=config, scheduler=clock.schedule, monotonic=lambda: clock.ms / 1000
        )

    owner = open_owner()

    def append(identifier, text):
        catalog.append_message(
            identifier, {"role": "user", "content": text}, session_key=key(identifier)
        )

    def idle():
        if not owner.controller.wait_idle(timeout=30):
            raise TimeoutError("The admitted background session index job did not finish")
        owner.controller.raise_if_failed()

    def snapshot(queries=fixture["queries"]):
        # An independent reader cannot trigger search-time index repairs.
        with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True)) as db:
            return {
                query: [
                    row[0]
                    for row in db.execute(
                        "SELECT c.path FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.id "
                        "WHERE chunks_fts MATCH ? AND c.source = 'sessions' ORDER BY c.path",
                        (query,),
                    )
                ]
                for query in queries
            }

    try:
        owner.store.reindex(owner.kit.memory.workspace)
        owner.controller.start()
        idle()
        with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True)) as db:
            anchor = db.execute(
                "SELECT c.path FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.id "
                "WHERE chunks_fts MATCH 'compass' AND c.source = 'memory'"
            ).fetchall()
        if anchor != [("MEMORY.md",)]:
            raise ValueError("The initial keyword index does not contain the workspace note")
        first, second = fixture["first"], fixture["second"]
        append(first["id"], first["text"])
        clock.advance(fixture["secondAtMs"])
        append(second["id"], second["text"])
        append(first["id"], fixture["append"])
        timing = []
        for at in fixture["sampleAtMs"]:
            clock.advance(at)
            idle()
            timing.append({"atMs": at, "hits": snapshot()})
        clock.advance(fixture["settleAtMs"])
        idle()
        settled = snapshot()
    finally:
        owner.close()
    append(first["id"], fixture["whileClosed"])
    closed = snapshot()
    owner = open_owner()
    try:
        owner.controller.start()
        idle()
        restart = clock.ms
        quiet = fixture["restartWindowMs"]

        def sample(at, word):
            clock.advance(at)
            idle()
            return snapshot([word])[word]

        before_reopen = sample(restart + quiet - 1, "amber")
        clock.advance(restart + quiet)
        idle()
        reopened = snapshot()

        word = fixture["turnWord"]
        owner.controller.set_agent_busy(True)
        append(first["id"], word)
        busy = sample(clock.ms + fixture["turnDurationMs"], word)
        owner.controller.set_agent_busy(False)
        idle_at = clock.ms
        turn = [busy, sample(idle_at + quiet - 1, word), sample(idle_at + quiet, word)]

        word = fixture["burstWord"]
        deadline = restart + fixture["recoveryIntervalMs"]
        clock.advance(deadline)
        idle()
        deadline += fixture["recoveryIntervalMs"]
        for at in range(clock.ms, deadline, fixture["updateIntervalMs"]):
            clock.advance(at)
            append(second["id"], word)
        continuous = [sample(deadline - 1, word), sample(deadline, word)]

        # A separate process commits a transcript without notifying this owner.
        owner.controller.set_agent_busy(True)
        word = fixture["recoveryWord"]
        writer = multiprocessing.get_context("spawn").Process(
            target=append_offline, args=(catalog.path, first["id"], key(first["id"]), word))
        writer.start()
        writer.join()
        if writer.exitcode != 0:
            raise RuntimeError("The independent transcript writer failed")
        deadline += fixture["recoveryIntervalMs"]
        recovery = [sample(deadline - 1, word), sample(deadline, word)]
        owner.controller.set_agent_busy(False)
    finally:
        owner.close()
    return {
        "sessionIndexPublicationTiming": timing,
        "sessionIndexAfterQuietPeriod": settled,
        "sessionIndexWhileClosed": closed,
        "sessionIndexAfterReopen": reopened,
        "sessionIndexBeforeRestartQuietPeriod": before_reopen,
        "sessionIndexActiveTurn": turn,
        "sessionIndexContinuousWrites": continuous,
        "sessionIndexMissedNotification": recovery,
    }


if __name__ == "__main__":
    directory, fixture = map(Path, sys.argv[1:])
    rows = observe(directory, json.loads(fixture.read_bytes()))
    (directory / "session-index-results.json").write_text(json.dumps(rows))
