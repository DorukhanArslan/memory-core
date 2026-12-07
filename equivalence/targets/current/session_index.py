"""Read the published keyword index after the managed host receives transcript changes."""

from contextlib import closing
import json
from pathlib import Path
import sched
import sqlite3
import sys
from types import SimpleNamespace

from memory_core import FeatureFlags, MemoryConfig
from memory_core.host.managed_session import ManagedHostSession
from memory_core.session_catalog import MemorySessionCatalog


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
            root, catalog=catalog, config=config, scheduler=clock.schedule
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

    def snapshot():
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
                for query in fixture["queries"]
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
        clock.advance(clock.ms + fixture["restartWindowMs"])
        idle()
        reopened = snapshot()
    finally:
        owner.close()
    return {
        "sessionIndexPublicationTiming": timing,
        "sessionIndexAfterQuietPeriod": settled,
        "sessionIndexWhileClosed": closed,
        "sessionIndexAfterReopen": reopened,
    }


if __name__ == "__main__":
    directory, fixture = map(Path, sys.argv[1:])
    rows = observe(directory, json.loads(fixture.read_bytes()))
    (directory / "session-index-results.json").write_text(json.dumps(rows))
