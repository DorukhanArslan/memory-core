from __future__ import annotations

from contextlib import nullcontext
from collections.abc import Collection, Mapping, Sequence
from copy import deepcopy
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from memory_remains.bootstrap import DEFAULT_WORKSPACE_LAYOUT, WorkspaceLayout
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.consolidation.automatic import AutomaticDreaming
from memory_remains.consolidation.origins import IndexRevisionFence
from memory_remains.curation import CurationPolicy, CurationResult, MemoryCurator
from memory_remains.embeddings.base import EmbeddingProvider
from memory_remains.index.sqlite_store import SQLiteMemoryStore, validate_store_config
from memory_remains.project_name import workspace_state_dir
from memory_remains.session_catalog import MemorySessionCatalog, normalize_session_agent_id
from memory_remains.runtime_identity import MEMORY_REMAINS_RUNTIME_IDENTITY, RuntimeIdentity
from memory_remains.session_visibility import SessionVisibilityContext, is_incognito_session_key
from memory_remains.tools.memory_get import memory_get
from memory_remains.tools.memory_search import MemorySearchToolContext, memory_search
from memory_remains.workspace import MemoryWorkspace, workspace_index_lock
from memory_remains.memory_write_provenance import MemoryWriteProvenanceObserver


_curation_index_pending: ContextVar[tuple[object, dict[str, bool]] | None] = ContextVar(
    "curation_index_pending", default=None,
)

DEFAULT_MEMORY_MD_TEMPLATE = """# MEMORY.md

Curated long-term memory for durable facts, preferences, decisions, and summaries.

Keep detailed daily notes in memory/YYYY-MM-DD.md.
"""


class _IndexedMemoryCurator(MemoryCurator):
    """Guard only the SDK's own synchronous write-and-index operation.

    Arbitrary after-write callbacks keep the generic curator's unlocked
    contract, including callbacks which join a refresh in another thread.
    """

    _index_after_write: Callable[[CurationResult], None] | None = None

    def dispatch(self, name: str, arguments: Mapping[str, object] | str | None = None, *,
                 memory_flush: bool = False, dated_daily_notes: bool = False,
                 write_provenance: MemoryWriteProvenanceObserver | None = None) -> dict:
        pending = {"pending": False}
        token = _curation_index_pending.set((self, pending))
        try:
            result = super().dispatch(name, arguments, memory_flush=memory_flush,
                                      write_provenance=write_provenance, dated_daily_notes=dated_daily_notes)
            if pending["pending"]:
                result["indexStatus"] = "pending"
            return result
        finally:
            _curation_index_pending.reset(token)

    def _edit(
        self, operation: str, name: str, edit: Callable[[str], tuple[str, str]],
        *, memory_flush: bool, require_existing: bool = False,
    ) -> CurationResult:
        guard = (workspace_index_lock(self.root)
                 if self.after_write is self._index_after_write else nullcontext())
        with guard:
            return super()._edit(operation, name, edit, memory_flush=memory_flush,
                                 require_existing=require_existing)

    def append_daily_note(
        self, text: str, *, date: str | None = None, memory_flush: bool = False,
    ) -> CurationResult:
        guard = (workspace_index_lock(self.root)
                 if self.after_write is self._index_after_write else nullcontext())
        with guard:
            return super().append_daily_note(text, date=date, memory_flush=memory_flush)


@dataclass(frozen=True)
class Memory:
    config: MemoryConfig
    workspace: MemoryWorkspace
    store: SQLiteMemoryStore
    session_visibility: SessionVisibilityContext | None = None
    source_policy: Mapping[str, Any] | None = None
    _dreaming: AutomaticDreaming | None = field(default=None, repr=False, compare=False)

    @classmethod
    def from_workspace(
        cls,
        workspace_dir: str | Path = ".",
        *,
        embedding_provider: EmbeddingProvider | None = None,
        config: MemoryConfig | None = None,
        initialize: bool = True,
        reindex: bool = True,
        revision_fence: IndexRevisionFence | None = None,
        artifact_provenance: MemoryArtifactProvenanceStore | None = None,
        session_catalog: MemorySessionCatalog | None = None,
        session_visibility: SessionVisibilityContext | None = None,
        source_policy: Mapping[str, Any] | None = None,
        dreaming: bool = False,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> Memory:
        """Open the workspace. Opt into batched Light, REM and Deep with dreaming=True."""
        root = Path(workspace_dir).resolve()
        resolved_config = config or MemoryConfig(workspace_dir=root)
        if Path(resolved_config.workspace_dir).resolve() != root:
            raise ValueError(
                "config.workspace_dir belongs to a different workspace; select its matching "
                "configuration or use SubjectMemory.open to rebase a shared subject configuration"
            )
        if session_catalog is not None:
            if session_catalog.agent_id != normalize_session_agent_id(resolved_config.agent_id):
                raise ValueError("The session catalog belongs to a different agent")
            if session_visibility is None:
                session_visibility = SessionVisibilityContext.from_catalog(session_catalog)
        workspace = MemoryWorkspace(
            root, agent_id=resolved_config.agent_id, session_catalog=session_catalog,
            index_sources=source_policy["sources"] if source_policy is not None else None,
        )
        # Raise on an invalid provider/flag/agent-id combination before any
        # directory or MEMORY.md is created.
        validate_store_config(resolved_config, embedding_provider)
        if initialize:
            initialize_memory_remains_workspace(workspace.root)
        store = SQLiteMemoryStore(
            resolved_config, embedding_provider, revision_fence=revision_fence,
            artifact_provenance=artifact_provenance,
        )
        store.refresh_on_open(workspace, reindex=reindex)
        memory = cls(
            config=resolved_config, workspace=workspace, store=store,
            session_visibility=session_visibility,
            source_policy=deepcopy(dict(source_policy)) if source_policy is not None else None,
        )
        return memory._with_dreaming(on_event=on_event) if dreaming else memory

    def _with_dreaming(
        self, *, timezone: str = "UTC", identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
        now_ms: Callable[[], int] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> Memory:
        if self._dreaming is not None and self._dreaming.enabled:
            return self
        return replace(self, _dreaming=AutomaticDreaming(
            self.workspace, self.store, timezone=timezone, identity=identity, now_ms=now_ms, on_event=on_event,
        ))

    def close(self) -> None:
        """Drain pending dreaming and stop scheduling it. Safe to call more than once."""
        if self._dreaming is not None:
            self._dreaming.close()

    def __enter__(self) -> Memory:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        min_score: float = 0.0,
        corpus: str = "all",
        active_project_keys: Sequence[str] | None = None,
        agent_session_key: str | None = None,
        context: MemorySearchToolContext | None = None,
    ) -> dict:
        host_options: dict[str, Any] = {}
        if active_project_keys is not None:
            host_options["active_project_keys"] = active_project_keys
        context_options: dict[str, Any] = {}
        if self.session_visibility is not None and (
            context is None or context.session_visibility is None
        ):
            context_options["session_visibility"] = self.session_visibility
        if self.source_policy is not None and (context is None or context.source_policy is None):
            context_options["source_policy"] = deepcopy(dict(self.source_policy))
        owner = None
        events: list[dict[str, Any]] = []
        if (self._dreaming is not None and self._dreaming.enabled
                and (context is None or context.recall is None)
                and not is_incognito_session_key(agent_session_key or "")):
            # Record only the raw hits admitted by the search visibility and ranking rules.
            owner = self._dreaming.recall_owner(events)
            context_options["recall"] = owner
        if context_options:
            context = replace(context or MemorySearchToolContext(), **context_options)
        if context is not None:
            host_options["context"] = context
        if agent_session_key is not None:
            host_options["agent_session_key"] = agent_session_key
        result = memory_search(
            self.config,
            self.store,
            query=query,
            max_results=max_results,
            min_score=min_score,
            corpus=corpus,
            **host_options,
        )
        if owner is not None and self._dreaming is not None:
            owner.wait()
            self._dreaming.after_search(events)
        return result

    def get(
        self,
        path: str,
        *,
        from_line: int | None = None,
        lines: int | None = None,
        corpus: str = "memory",
    ) -> dict:
        return memory_get(
            self.config,
            path=path,
            from_line=from_line,
            lines=lines,
            corpus=corpus,
        )

    def curator(
        self,
        *,
        layout: WorkspaceLayout = DEFAULT_WORKSPACE_LAYOUT,
        policy: CurationPolicy | None = None,
        timezone: str = "UTC",
        now_ms: Callable[[], int] | None = None,
        index_sources: Collection[str] | None = None,
        defer_cold_index: bool = False,
    ) -> MemoryCurator:
        """Curated writes for this workspace (memory-remains extension, see memory_remains.curation).

        The curator uses this memory's feature flags and reindexes the store
        after each write to MEMORY.md, USER.md or a daily note, the default
        files memory_search indexes. PROACTIVE_PREFERENCES.md writes skip it.
        The refresh runs synchronously after the write is committed, reusing
        unchanged chunks and cached document embeddings. If it fails, the write
        stands and the result carries ``after_write_error`` (``afterWriteError``
        in the tool payload).
        The default write and refresh serialize per workspace in this process.
        Replacing ``after_write`` restores the generic unlocked callback contract.
        An explicit source scope retains the same write/index lock. With
        ``defer_cold_index``, a cold scoped write commits its file and reports
        ``indexStatus=pending`` through dispatch instead of bootstrapping other
        corpora or inventing an indexing error. An explicitly selected managed
        ``on-search`` owner also defers warm memory publication through that
        path; the search's pinned read generation admits its actual publisher.
        """
        scope = tuple(index_sources) if index_sources is not None else None
        if scope is not None and (not scope or not set(scope) <= {"memory", "sessions"}):
            raise ValueError("Curator index_sources must contain memory/sessions names")
        if defer_cold_index and scope is None:
            raise ValueError("Deferred cold indexing requires an explicit source scope")

        def reindex(result: CurationResult) -> None:
            if result.path in (layout.memory_file, "USER.md") or result.path.startswith("memory/"):
                published = self._refresh_index(sources=scope, defer_cold=defer_cold_index)
                if self._dreaming is not None and result.path.startswith("memory/"):
                    self._dreaming.request()
                marker = _curation_index_pending.get()
                if not published and marker is not None and marker[0] is curator:
                    marker[1]["pending"] = True

        curator = _IndexedMemoryCurator(
            self.workspace.root,
            layout=layout,
            policy=policy,
            flags=self.config.effective_flags(),
            after_write=reindex,
            timezone=timezone,
            now_ms=now_ms,
        )
        curator._index_after_write = reindex
        return curator

    def _refresh_index(self, *, sources: Collection[str] | None = None,
                       defer_cold: bool = False) -> bool:
        """Publish the actual requested scope; deferral never changes store APIs."""
        if sources is None:
            self.store.reindex(self.workspace)
        else:
            # A managed on-search owner may retain a committed source until a
            # real search admits its background publisher. Ordinary stores and
            # the existing managed policy return no deferral decision.
            deferred = getattr(self.store, "_defer_memory_publication", None) if defer_cold else None
            if deferred is not None:
                published = deferred(self.workspace, sources=sources)
                if published is not None:
                    return published
            if defer_cold and self.store.index_identity()["status"] != "valid":
                return False
            self.store.reindex_sources(self.workspace, sources=sources)
        return True


def initialize_memory_remains_workspace(workspace_dir: str | Path) -> None:
    root = Path(workspace_dir)
    root.mkdir(parents=True, exist_ok=True)
    workspace_state_dir(root).mkdir(exist_ok=True)
    (root / "memory").mkdir(exist_ok=True)
    memory_path = root / "MEMORY.md"
    if not memory_path.exists():
        memory_path.write_text(DEFAULT_MEMORY_MD_TEMPLATE, encoding="utf-8")


# Import name used by 0.2.0.
initialize_memory_core_workspace = initialize_memory_remains_workspace
