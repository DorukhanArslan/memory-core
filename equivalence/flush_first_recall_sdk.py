"""Observe ordered publications on the same standalone store used by first recall."""
from __future__ import annotations

import base64
from contextlib import closing, ExitStack
from pathlib import Path
import sqlite3
from threading import Event, current_thread, get_ident
from unittest.mock import patch

from memory_core.index.sqlite_store import INDEX_SOURCES_TABLE


class FirstRecallPublication:
    def __init__(self, memory, target: Path, phase: str, resources: ExitStack):
        if phase not in {"after-first-pair", "during-first-query", "before-first-pair", "between-first-queries"}:
            raise ValueError(f"Unknown first-recall publication phase: {phase}")
        self.phase = phase
        self.memory = memory
        self.store = memory.store
        self.target = target
        self.relative = target.relative_to(memory.workspace.root).as_posix()
        self.events = []
        self.owner = get_ident()
        self.entered = Event()
        self.release = Event()
        self.completed = Event()
        self.worker_done = Event()
        self.query = None
        self.pair = None
        resources.enter_context(patch.object(self.store, "publish_prepared_index",
            self._observe_publisher(self.store.publish_prepared_index)))
        if phase == "during-first-query":
            resources.enter_context(patch.object(self.store, "attach_recall_metadata",
                self._observe_enrichment(self.store.attach_recall_metadata)))
        resources.callback(self.close)
        self.mark("warmed")

    def close(self):
        self.release.set()
        if self.entered.is_set():
            self.wait(self.worker_done, "publisher shutdown")

    def receipt(self, directory: Path):
        return {
            "phase": self.phase,
            "events": self.events,
            "storage": {
                "root": directory.name,
                "target": self.target.relative_to(directory).as_posix(),
                "index": self.store.path.relative_to(directory).as_posix(),
                "session": "state.json",
                "transcript": "source.json",
                "provenance": "provenance.sqlite",
            },
        }

    def state(self):
        uri = self.store.path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("BEGIN")
            chunks = [
                {"id": row_id, "path": path, "text": text}
                for row_id, path, text in db.execute(
                    "SELECT id,path,text FROM chunks WHERE path=? ORDER BY id", (self.relative,)
                )
            ]
            sources = [
                {"path": path, "hash": digest}
                for path, digest in db.execute(
                    f"SELECT path,hash FROM {INDEX_SOURCES_TABLE} WHERE path=? ORDER BY source",
                    (self.relative,),
                )
            ]
            journal = db.execute("PRAGMA journal_mode").fetchone()[0]
            revision = self.store.index_revision(db=db)
        return {
            "chunks": chunks, "sources": sources,
            "targetBytesBase64": base64.b64encode(self.target.read_bytes()).decode("ascii"),
            "journalMode": journal, "revision": revision,
        }

    def mark(self, mark, **fields):
        self.events.append({"mark": mark, "state": self.state(), **fields})

    @staticmethod
    def wait(event, what):
        if not event.wait(15):
            raise TimeoutError(f"First-recall boundary did not observe {what}")

    def _observe_publisher(self, original):
        def publish(prepared, expected_revision, **kwargs):
            if get_ident() == self.owner:
                return original(prepared, expected_revision, **kwargs)
            worker = {"workerId": get_ident(), "workerName": current_thread().name, "reason": "flush"}
            try:
                self.mark("publisher-enter", **worker, expectedRevision=expected_revision)
                self.entered.set()
                self.wait(self.release, "release of original publisher")
                result = original(prepared, expected_revision, **kwargs)
                self.mark("publisher-completed", **worker, returnValue=result)
                self.completed.set()
                return result
            finally:
                self.worker_done.set()
        return publish

    def _release_publisher(self):
        self.wait(self.entered, "entry into original publisher")
        self.mark("release-publisher", reason="flush", callerId=get_ident())
        self.release.set()
        self.wait(self.completed, "SQLite publication commit")

    def _observe_enrichment(self, original):
        def enrich(candidates, **kwargs):
            if (get_ident() != self.owner or self.pair != "first" or self.release.is_set()
                    or kwargs.get("db") is not None or not candidates):
                return original(candidates, **kwargs)
            ids = [candidate.id for candidate in candidates]
            self.mark("before-enrichment", pair=self.pair, query=self.query, candidateIds=ids)
            self._release_publisher()
            result = original(candidates, **kwargs)
            self.mark("after-enrichment", pair=self.pair, query=self.query,
                      resultIds=[candidate.id for candidate in result])
            return result
        return enrich

    def before_first_pair(self):
        self.mark("after-flush")
        if self.phase == "before-first-pair":
            self.mark("before-first-sync")
            self._release_publisher()
            self.store.reindex(self.memory.workspace)
            self.mark("after-first-sync")

    def before_query(self, query, pair):
        self.query, self.pair = query, pair
        self.mark("before-query", query=query, pair=pair)

    def after_query(self, query, pair, response):
        self.mark("after-query", query=query, pair=pair, response=response)
        self.query = self.pair = None
        if self.phase == "between-first-queries" and pair == "first" and not self.release.is_set():
            self._release_publisher()

    def after_first_pair(self):
        if self.phase == "after-first-pair":
            self._release_publisher()
        if self.phase == "during-first-query" and not self.completed.is_set():
            raise RuntimeError("First recall did not publish between lexical hits and live enrichment")
