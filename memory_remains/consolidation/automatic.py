"""Coalesce daily writes and eligible recalls into managed background dreaming."""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace
import logging
import threading
import time
from typing import Any

from memory_remains._file_lock import exclusive_file_lock
from memory_remains.consolidation.managed_dreaming import (
    DREAMING_EVENT_TEXT,
    DreamingWorkspace,
    ManagedDreamingOptions,
    run_managed_dreaming_turn,
)
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.runtime_identity import RuntimeIdentity
from memory_remains.tools.memory_search import MemorySearchRecallOwner
from memory_remains.workspace import MemoryWorkspace, check_writable_memory_file, workspace_index_lock

_LOG = logging.getLogger(__name__)
_BATCH_SECONDS = 30.0


class _DreamQueue:
    """One lazy worker per process. Keep only workspaces with outstanding work.

    A fixed window from the first signal bounds the wait even on a busy chat.
    Remove the batch before execution so a concurrent signal gets another turn.
    """

    def __init__(self) -> None:
        self.condition = threading.Condition()
        # Even two handles for the same directory can own different trust ledgers.
        self.pending: OrderedDict[AutomaticDreaming, float] = OrderedDict()
        self.worker: threading.Thread | None = None
        self.running: AutomaticDreaming | None = None

    def submit(self, job: AutomaticDreaming) -> None:
        with self.condition:
            if not job.enabled or job in self.pending:
                return
            self.pending[job] = time.monotonic() + _BATCH_SECONDS
            if self.worker is None:
                self.worker = threading.Thread(target=self._work, name="memory-dreaming", daemon=True)
                try:
                    self.worker.start()
                except RuntimeError:
                    self.worker = None
                    del self.pending[job]
                    _LOG.warning("Could not start background dreaming")

    def close(self, job: AutomaticDreaming) -> None:
        with self.condition:
            job.enabled = False
            if job in self.pending:
                self.pending[job] = 0.0
                self.pending.move_to_end(job, last=False)
                self.condition.notify_all()
            if threading.current_thread() is not self.worker:
                self.condition.wait_for(lambda: self.running is not job and job not in self.pending)

    def _work(self) -> None:
        while True:
            with self.condition:
                if not self.pending:
                    self.worker = None
                    return
                job, when = next(iter(self.pending.items()))
                delay = when - time.monotonic()
                if delay > 0:
                    self.condition.wait(delay)
                    continue
                self.pending.pop(job)
                self.running = job
            try:
                job.run()
            except BaseException as error:
                # Even a cancelled callback must not strand other owners on this worker.
                _LOG.warning("Background dreaming failed (%s)", type(error).__name__)
            finally:
                with self.condition:
                    self.running = None
                    self.condition.notify_all()


_QUEUE = _DreamQueue()


@dataclass
class _BoundIndex:
    """Keep the original catalog and source scope when Deep reindexes a plain store."""

    bound_workspace: MemoryWorkspace
    store: SQLiteMemoryStore

    def reindex(self, workspace: MemoryWorkspace) -> int:
        return self.store.reindex(workspace)

    def count_chunks(self) -> int:
        return self.store.count_chunks()


class AutomaticDreaming:
    """Activation for a single workspace. No thread is started until the first signal."""

    def __init__(
        self, workspace: MemoryWorkspace, store: SQLiteMemoryStore, *, timezone: str, identity: RuntimeIdentity,
        now_ms: Callable[[], int] | None, on_event: Callable[[dict[str, Any]], None] | None,
    ) -> None:
        self.store = store
        self.workspace = workspace
        self.timezone = timezone
        self.identity = identity
        self.now_ms = now_ms
        self.on_event = on_event
        self.enabled = True

    def request(self) -> None:
        _QUEUE.submit(self)

    def close(self) -> None:
        _QUEUE.close(self)

    def after_search(self, events: list[dict[str, Any]]) -> None:
        if any(event["type"] == "memory.recall.recorded" for event in events):
            self.request()
        self._notify(events)

    def _notify(self, events: list[dict[str, Any]]) -> None:
        if self.on_event is None:
            return
        for event in events:
            try:
                self.on_event(event)
            except Exception as error:
                _LOG.warning("Dreaming observer failed (%s)", type(error).__name__)

    def recall_owner(self, events: list[dict[str, Any]]) -> MemorySearchRecallOwner:
        fence = self.store.revision_fence
        return MemorySearchRecallOwner(
            self.store.config, origins=fence.ledger if fence else None,
            timezone=self.timezone, on_event=events.append,
        )

    def run(self) -> None:
        # The managed pipeline takes its own short-term lock within each phase.
        # Serialize the whole cycle separately, including against curated writes.
        root = self.workspace.root
        if not root.is_dir() or root.resolve() != root:
            return
        guard = "memory/.dreams/automatic.lock"
        check_writable_memory_file(root, guard)
        (root / guard).parent.mkdir(parents=True, exist_ok=True)
        events: list[dict[str, Any]] = []
        with (root / guard).open("a+b") as handle, exclusive_file_lock(handle), workspace_index_lock(root):
            store = self.store
            fence = store.revision_fence
            config = replace(store.config, workspace_dir=root)
            index = store if hasattr(store, "bound_workspace") else _BoundIndex(self.workspace, store)
            target = DreamingWorkspace(
                config, index, (config.agent_id,),
                origins=fence.ledger if fence else None, artifact_provenance=store.artifact_provenance,
            )
            run_managed_dreaming_turn(
                trigger="heartbeat", cleaned_body=DREAMING_EVENT_TEXT,
                workspaces=[target], options=ManagedDreamingOptions(timezone=self.timezone),
                identity=self.identity, now_ms=self.now_ms, on_event=events.append,
            )
        # Do not run user callbacks under a publication or workspace lock.
        self._notify(events)
