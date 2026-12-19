"""The host kit: the memory behaviour of one workspace as a few entry points.

``HostKit`` composes the core functions a host would otherwise call in order (workspace
seeding, the memory tools, the injected context, the memory flush, the session-memory hook,
the heartbeat turn). It never calls a model and keeps no per-session state: the host stores a
:class:`~memory_remains.host.session.SessionState` per session and gets new copies back. See
docs/host_kit.md for the integration steps.
"""

from __future__ import annotations

import logging
import sqlite3

import os
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, get_args

from memory_remains._memory_flush_constants import CONVERSATION_CONTEXT_HEADER
from memory_remains.automation import (
    AutomationJob,
    AutomationStore,
    FileAutomationStore,
    due_automation_jobs,
    is_heartbeat_task_job,
    record_automation_job_run,
    heartbeat_scheduled_tasks,
)
from memory_remains.bootstrap import (
    DEFAULT_BOOTSTRAP_MAX_CHARS,
    DEFAULT_BOOTSTRAP_TOTAL_MAX_CHARS,
    DEFAULT_WORKSPACE_LAYOUT,
    WorkspaceContext,
    WorkspaceInitResult,
    WorkspaceLayout,
    build_startup_context,
    build_workspace_context,
    format_session_reset_transcript_prompt,
    initialize_agent_workspace,
    resolve_bare_session_reset_prompt_state,
    should_apply_startup_context,
)
from memory_remains.bootstrap.budget import BootstrapPromptWarningMode
from memory_remains.bootstrap.files import (
    BootstrapContextMode,
    BootstrapContextRunKind,
    BootstrapMode,
    ContextInjectionMode,
)
from memory_remains.client import Memory
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.current_time import DEFAULT_TIME_FORMAT, TimeFormat, resolve_time_format, resolve_user_timezone
from memory_remains.curation import CurationPolicy, MemoryCurator
from memory_remains.embeddings.base import EmbeddingProvider
from memory_remains.heartbeat import prepare_heartbeat_turn, resolve_message_text
from memory_remains.heartbeat_events import HeartbeatSystemEvent
from memory_remains.heartbeat_scratch import HeartbeatScratchState, resolve_heartbeat_store_scratch
from memory_remains.host._calls import ToolCallRefused, read_tool_call, tool_error
from memory_remains.host.flush import FlushRequest
from memory_remains.host.heartbeat_run import HeartbeatRun, ScheduledHeartbeatWake
from memory_remains.host.heartbeat_scheduler import HeartbeatScheduler
from memory_remains.host.session import SessionState, TurnUsage, apply_turn_usage
from memory_remains.host.tool_calls import ToolCallRepair, repair_tool_calls
from memory_remains.memory_write_provenance import MemoryWriteProvenanceObserver
from memory_remains.memory_flush import (
    MemoryFlushFailureOutcome,
    MemoryFlushPlan,
    MemoryFlushTriggerDecision,
    build_memory_flush_plan_from_config,
    ensure_memory_flush_target_file,
    has_already_flushed_for_current_compaction,
    record_memory_flush_failure,
    resolve_memory_flush_runtime_accounting,
    resolve_memory_flush_runtime_skip,
)
from memory_remains.memory_paths import UnsafeMemoryPathError
from memory_remains.prompt_section import build_prompt_section
from memory_remains.runtime_context_prompt import build_runtime_context_system_context
from memory_remains.runtime_identity import MEMORY_REMAINS_RUNTIME_IDENTITY, OPENCLAW_COMPAT_RUNTIME_IDENTITY, RuntimeIdentity
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_memory import SessionMemoryResult, SlugGenerator, save_session_memory
from memory_remains.project_name import workspace_state_dir
from memory_remains.standing_intents import IntentAudience, StandingIntentStore, execute_intent, intent_tool_definition, render_standing_intents
from memory_remains.session_visibility import (
    SessionVisibilityContext, is_incognito_session_key, normalize_session_agent_id, resolve_session_agent_id,
)
from memory_remains.tools.common import MemoryToolError, format_error_message, to_tool_error
from memory_remains.tools.search_factory import create_memory_search_tool, prepare_memory_search_arguments
from memory_remains.tools.memory_get import (
    MEMORY_GET_TOOL_NAME,
    execute_memory_get_tool,
    memory_get_tool_definition,
)
from memory_remains.tools.memory_search import (
    MEMORY_SEARCH_TOOL_NAME,
    MemorySearchToolContext,
    memory_search_tool_definition,
)

# Session kinds that get upstream's minimal system prompt, which has no Memory Recall section
# (src/agents/system-prompt.ts:202-225 buildMemorySection returns nothing when isMinimal).
MINIMAL_PROMPT_KINDS = frozenset({"subagent", "cron"})
# Upstream DEFAULT_CONTEXT_TOKENS (src/agents/defaults.ts:6): the flush window when the host
# does not know the model's context size.
DEFAULT_CONTEXT_WINDOW_TOKENS = 200_000
# The reason of a HostKit.request_flush run (memory-remains extension, decision Q6).
_FORCED_FLUSH_REASON = "forced"
# The core's Literal types, so a value check never drifts from them.
_RUN_KINDS = (None, *get_args(BootstrapContextRunKind))
_CONTEXT_MODES = get_args(BootstrapContextMode)
_BOOTSTRAP_MODES = get_args(BootstrapMode)


_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class TurnContext:
    """What one turn sends the model, and the session state to pass to ``after_turn``.

    ``system_prompt`` is the stable part (Memory Recall, then the workspace's bootstrap
    sections and Project Context) for above a prompt-cache boundary; ``runtime_context`` the
    marker-wrapped dynamic block for below it. ``memory_recall`` holds the Memory Recall lines
    inside ``system_prompt`` and ``workspace`` the core result they were built from.
    ``workspace_init`` is ``None`` when the call ran no ensure.
    """

    session: SessionState
    system_prompt: str
    runtime_context: str | None
    tools: tuple[dict[str, Any], ...]
    memory_recall: tuple[str, ...]
    workspace: WorkspaceContext
    workspace_init: WorkspaceInitResult | None
    project_memory: str = ""
    prepend_context: str = ""


@dataclass(frozen=True)
class TurnRecord:
    """A completed turn: the session with its token snapshot and the flush decision.

    ``flush_plan`` is the plan for the turn's context window (the meter's terms);
    ``flush_decision`` is ``explain_memory_flush_trigger``'s answer. ``flush`` is set when the
    flush is due; ``flush_failure`` when it was due but its target file could not be created,
    which counts as one failed flush, as upstream (``session`` then carries that strike).
    """

    session: SessionState
    flush_plan: MemoryFlushPlan | None
    flush_decision: MemoryFlushTriggerDecision
    flush: FlushRequest | None = None
    flush_failure: MemoryFlushFailureOutcome | None = None


@dataclass(frozen=True)
class ResetTurn:
    """The turn a bare ``/new`` or ``/reset`` starts (upstream prompt-prelude.ts:200-225).

    ``model_prompt`` is the next user message for the model: ``startup_context`` (when the
    bootstrap mode is ``none``) and the reset ``prompt``, joined by a blank line.
    ``transcript_prompt`` is what the transcript records instead.
    """

    model_prompt: str
    transcript_prompt: str
    bootstrap_mode: BootstrapMode
    startup_context: str | None
    prompt: str

    def to_json(self) -> dict[str, Any]:
        return {
            "modelPrompt": self.model_prompt,
            "transcriptPrompt": self.transcript_prompt,
            "bootstrapMode": self.bootstrap_mode,
            "startupContext": self.startup_context,
            "prompt": self.prompt,
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> ResetTurn:
        """Read :meth:`to_json` output; ``ValueError`` for anything else.

        ``modelPrompt``, ``transcriptPrompt``, ``bootstrapMode`` and ``prompt`` are required; a
        missing ``startupContext`` reads as null and unknown keys are ignored.
        """
        if not isinstance(data, Mapping):
            raise ValueError("not a reset turn: expected an object")
        texts = {}
        for key in ("modelPrompt", "transcriptPrompt", "prompt"):
            if not isinstance(data.get(key), str):
                raise ValueError(f"not a reset turn: {key} must be a string")
            texts[key] = data[key]
        mode = data.get("bootstrapMode")
        if mode not in _BOOTSTRAP_MODES:
            raise ValueError(f"not a reset turn: unknown bootstrapMode {mode!r}")
        startup = data.get("startupContext")
        if startup is not None and not isinstance(startup, str):
            raise ValueError("not a reset turn: startupContext must be a string or null")
        return cls(
            model_prompt=texts["modelPrompt"],
            transcript_prompt=texts["transcriptPrompt"],
            bootstrap_mode=mode,
            startup_context=startup,
            prompt=texts["prompt"],
        )


@dataclass(frozen=True)
class NewSession:
    """A new session after ``/new`` or ``/reset``: same key and kind, new id, fresh entry.

    ``saved`` is the ending session's memory file or ``None`` for incognito. ``reset`` is set for a bare
    command only.
    """

    session: SessionState
    saved: SessionMemoryResult | None
    workspace_init: WorkspaceInitResult
    reset: ResetTurn | None


class HostKit:
    """The host kit for one workspace root.

    ``memory`` is the workspace's :class:`~memory_remains.client.Memory` (config, flags, store).
    The options are inputs of the core functions the kit composes. ``seed_bootstrap=None``
    seeds BOOTSTRAP.md only when ``templates`` supplies the layout's bootstrap file (memory-remains has
    no ritual text of its own); ``False`` marks setup complete at once.
    ``dreaming_enabled`` records search recalls. ``dreaming=True`` also runs background
    consolidation. Use the kit as a context manager or call :meth:`close` to drain it.
    """

    def __init__(
        self,
        memory: Memory,
        *,
        layout: WorkspaceLayout = DEFAULT_WORKSPACE_LAYOUT,
        templates: Mapping[str, str] | None = None,
        seed_bootstrap: bool | None = None,
        timezone: str = "UTC",
        time_format: TimeFormat = DEFAULT_TIME_FORMAT,
        identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
        curation_policy: CurationPolicy | None = None,
        bootstrap_max_chars: int = DEFAULT_BOOTSTRAP_MAX_CHARS,
        bootstrap_total_max_chars: int = DEFAULT_BOOTSTRAP_TOTAL_MAX_CHARS,
        context_injection: ContextInjectionMode = "always",
        truncation_warning_mode: BootstrapPromptWarningMode = "always",
        dreaming_enabled: bool = False,
        dreaming: bool = False,
        automation_store: AutomationStore | None = None,
        now_ms: Callable[[], int] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        artifact_provenance: MemoryArtifactProvenanceStore | None = None,
        flush_config: Mapping[str, Any] | None = None,
        flush_timezone: str | None = None,
        flush_read_tool: Mapping[str, Any] | None = None,
        flush_read_dispatch: Callable[[Mapping[str, Any]], dict[str, Any]] | None = None,
        active_project_keys: Sequence[str] | None = None,
        session_visibility: SessionVisibilityContext | None = None,
        source_policy: Mapping[str, Any] | None = None,
        curation_index_sources: Collection[str] | None = None,
        defer_cold_index: bool = False,
    ) -> None:
        self._session_visibility = (
            session_visibility if session_visibility is not None else memory.session_visibility
        )
        policy = source_policy if source_policy is not None else memory.source_policy
        self._source_policy = deepcopy(dict(policy)) if policy is not None else None
        # Writes, ingestion and indexing must consult the same host trust ledger.
        existing_provenance = memory.store.artifact_provenance
        if (artifact_provenance is not None and existing_provenance is not None
                and artifact_provenance.path != existing_provenance.path):
            raise ValueError("HostKit and memory store must use the same artifact provenance store")
        self._artifact_provenance = (
            artifact_provenance if artifact_provenance is not None else existing_provenance
        )
        self._root = memory.workspace.root
        self._intents = StandingIntentStore(
            workspace_state_dir(self._root) / "standing-intents.sqlite", memory.config.agent_id,
        )
        # The host's sink for the ``memory.recall.*`` events of recorded searches.
        self._on_event = on_event
        self._layout = layout
        self._templates = dict(templates) if templates is not None else None
        self._seed_bootstrap = (
            seed_bootstrap
            if seed_bootstrap is not None
            else layout.bootstrap_file in (self._templates or {})
        )
        self._timezone = timezone
        # Native flush plans use the agent's configured zone, falling back to the host.
        self._flush_timezone = (timezone if flush_timezone is None else
                                resolve_user_timezone(flush_timezone, host_timezone=timezone)[0])
        self._flush_config = deepcopy(dict(flush_config)) if flush_config is not None else {}
        if (flush_read_tool is None) != (flush_read_dispatch is None):
            raise ValueError("flush_read_tool and flush_read_dispatch must be supplied together")
        if flush_read_tool is not None and flush_read_tool.get("name") != "read":
            raise ValueError("the delegated flush read tool must be named read")
        if flush_read_dispatch is not None and not callable(flush_read_dispatch):
            raise TypeError("flush_read_dispatch must be callable")
        self._flush_read_tool = deepcopy(dict(flush_read_tool)) if flush_read_tool is not None else None
        self._flush_read_dispatch = flush_read_dispatch
        self._time_format = resolve_time_format(time_format)
        self._identity = identity
        # Project ranking context is supplied by the trusted host, never by
        # model-authored memory_search arguments. This kit stays immutable.
        self._active_project_keys = (
            tuple(active_project_keys) if active_project_keys is not None else None
        )
        self._bootstrap_max_chars = bootstrap_max_chars
        self._bootstrap_total_max_chars = bootstrap_total_max_chars
        self._context_injection = context_injection
        self._truncation_warning_mode = truncation_warning_mode
        self._dreaming_enabled = dreaming_enabled
        self._automation_store = (
            automation_store if automation_store is not None else FileAutomationStore(self._root)
        )
        self._clock = now_ms or (lambda: time.time_ns() // 1_000_000)
        self._curation_index_sources = tuple(curation_index_sources) if curation_index_sources is not None else None
        self._defer_cold_index = defer_cold_index
        if dreaming:
            memory = memory._with_dreaming(
                timezone=timezone, identity=identity, now_ms=self._clock, on_event=on_event,
            )
        self._memory = memory
        # The curator validates the timezone and the policy against the layout.
        self._curator = memory.curator(
            layout=layout, policy=curation_policy, timezone=timezone, now_ms=self._clock,
            index_sources=self._curation_index_sources, defer_cold_index=defer_cold_index,
        )
        memory.store.artifact_provenance = self._artifact_provenance

    @classmethod
    def open(
        cls,
        workspace_dir: str | os.PathLike[str],
        *,
        embedding_provider: EmbeddingProvider | None = None,
        config: MemoryConfig | None = None,
        session_catalog: MemorySessionCatalog | None = None,
        session_visibility: SessionVisibilityContext | None = None,
        source_policy: Mapping[str, Any] | None = None,
        **options: Any,
    ) -> HostKit:
        """Open a workspace: the store, the kit, one :meth:`ensure` and one reindex.

        ``options`` are the keyword options of ``__init__``. The store config is checked before
        anything is written (explicit vector search requires an embedder). ``Memory`` is opened without
        ``initialize_memory_remains_workspace``: its MEMORY.md would count as setup evidence and
        keep BOOTSTRAP.md from being seeded.
        """
        memory = Memory.from_workspace(
            Path(workspace_dir),
            embedding_provider=embedding_provider,
            config=config,
            initialize=False,
            reindex=False,
            session_catalog=session_catalog,
            session_visibility=session_visibility,
            source_policy=source_policy,
        )
        kit = cls(memory, **options)
        kit.ensure()
        memory.store.refresh_on_open(memory.workspace)
        return kit

    def close(self) -> None:
        """Finish any pending automatic consolidation for this workspace."""
        self._memory.close()

    def __enter__(self) -> HostKit:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def memory(self) -> Memory:
        return self._memory

    @property
    def curator(self) -> MemoryCurator:
        """The curator :meth:`dispatch` runs curated writes through (reindexes after them)."""
        return self._curator

    def _refresh_owned_index(self) -> bool:
        return self._memory._refresh_index(sources=self._curation_index_sources,
                                           defer_cold=self._defer_cold_index)

    def _refresh_flush_index(self, *, forced: bool) -> bool:
        if (not forced and self._identity == OPENCLAW_COMPAT_RUNTIME_IDENTITY and self._curation_index_sources is None
                and self._memory.store.defer_warm_flush(self._memory.workspace)):
            published = False
        else:
            published = self._refresh_owned_index()
        if self._memory._dreaming is not None:
            self._memory._dreaming.request()
        return published

    def ensure(self) -> WorkspaceInitResult:
        """Seed the workspace and run the BOOTSTRAP.md lifecycle.

        ``initialize_agent_workspace`` with the kit's layout, templates and seed setting:
        upstream runs ``ensureAgentWorkspace`` on every reply
        (src/auto-reply/reply/get-reply.ts:443-448), which is where BOOTSTRAP.md is reconciled
        away once setup evidence appears.
        """
        return initialize_agent_workspace(
            self._root,
            layout=self._layout,
            templates=self._templates,
            seed_bootstrap=self._seed_bootstrap,
            now_ms=self._clock(),
        )

    def tools(self, *, dated_daily_notes: bool = False, intent_audience: IntentAudience | None = None) -> list[dict[str, Any]]:
        """Provider-neutral ``{"name", "description", "parameters"}`` specs of the kit's tools.

        List the read and curation tools. Offer standing intents when the host supplies the current audience.
        """
        return [
            memory_search_tool_definition(),
            memory_get_tool_definition(),
            *([intent_tool_definition()] if intent_audience is not None else []),
            *self._curator.tool_definitions(dated_daily_notes=dated_daily_notes),
        ]

    def _intent_audience(self, session, audience):
        if audience is None or session.entry.get("incognito") or is_incognito_session_key(session.session_key):
            return None
        if not isinstance(audience, IntentAudience):
            raise TypeError("intent_audience must be an authenticated IntentAudience")
        if resolve_session_agent_id(session.session_key, self._memory.config.agent_id) != self._memory.config.agent_id:
            return None
        return audience

    def matching_reminders(self, session, user_text, audience):
        audience = self._intent_audience(session, audience)
        if not audience or not user_text:
            return ""
        if session.kind in {"cron", "heartbeat", "subagent"}:
            return ""
        if audience.provider != "webchat" and not audience.conversation_id:
            return ""
        try:
            return render_standing_intents(self._intents.match(user_text, audience, self._clock()))
        except (OSError, sqlite3.Error, ValueError):
            _log.warning("Standing intent matching failed for the current turn", exc_info=True)
            return ""

    def dispatch(
        self,
        name: str,
        arguments: Mapping[str, Any] | str | None,
        *,
        session: SessionState,
        write_provenance: MemoryWriteProvenanceObserver | None = None,
        dated_daily_notes: bool = False,
        intent_audience: IntentAudience | None = None,
    ) -> dict[str, Any]:
        """Run one tool call of the model and return the payload to send back verbatim.

        ``arguments`` is a mapping, its JSON text or ``None``. Every model-caused error is an
        ``{"status": "error", "tool", "error"}`` payload:
        invalid JSON, a non-object, a tool :meth:`tools` does not offer, bad params and refused
        curated writes (``MemoryToolInputError``), and any other ``Exception`` a tool raises.
        A dispatched curated publication error also retains the production
        owner's ``publication`` state so the host can reconcile before retrying.
        ``TypeError`` for a non-string name or arguments of another type.
        ``write_provenance`` is a trusted host observer for this call's curated commits;
        it is not read from model arguments and does not mutate the shared kit.
        """
        try:
            args = read_tool_call(name, arguments)
        except ToolCallRefused as refused:
            return refused.payload
        audience = self._intent_audience(session, intent_audience)
        if name not in {tool["name"] for tool in self.tools(dated_daily_notes=dated_daily_notes, intent_audience=audience)}:
            return tool_error(name, f"tool {name} is not available")
        try:
            if name == "intent":
                return execute_intent(self._intents, args, audience, session.session_id, self._clock())
            if name == MEMORY_SEARCH_TOOL_NAME:
                return self._memory_search(prepare_memory_search_arguments(args), session)
            if name == MEMORY_GET_TOOL_NAME:
                return execute_memory_get_tool(self._memory.config, args)
            return self._curator.dispatch(name, args, write_provenance=write_provenance,
                                          dated_daily_notes=dated_daily_notes)
        except MemoryToolError as error:
            return error.to_tool_error(name)
        except Exception as error:
            return to_tool_error(error, tool=name)

    def dispatcher(
        self, session: SessionState, *, write_provenance: MemoryWriteProvenanceObserver | None = None,
        intent_audience: IntentAudience | None = None,
    ) -> Callable[[str, Mapping[str, Any] | str | None], dict[str, Any]]:
        """:meth:`dispatch` bound to ``session``: ``FlushRequest.dispatch``'s two-argument shape.

        One tool-answering helper then serves a turn and its flush run. The returned function
        looks :meth:`dispatch` up at each call and adds nothing to it; ``TypeError`` at once for
        a ``session`` that is not a :class:`SessionState`.
        An optional ``write_provenance`` binds the owning turn's live write observer.
        """
        if not isinstance(session, SessionState):
            raise TypeError("session must be a SessionState")

        def run_tool(name: str, arguments: Mapping[str, Any] | str | None) -> dict[str, Any]:
            if intent_audience is not None:
                return self.dispatch(name, arguments, session=session, write_provenance=write_provenance, intent_audience=intent_audience)
            if write_provenance is None:
                return self.dispatch(name, arguments, session=session)
            return self.dispatch(name, arguments, session=session, write_provenance=write_provenance)

        return run_tool

    def _memory_search(self, args: dict[str, Any], session: SessionState) -> dict[str, Any]:
        memory = self._memory
        recording, on_event = self._dreaming_enabled, self._on_event
        automatic = memory._dreaming
        events: list[dict[str, Any]] = []
        if automatic is not None and automatic.enabled:
            recording = not (session.entry.get("incognito") or is_incognito_session_key(session.session_key))
            on_event = events.append
        tool = create_memory_search_tool(
            memory.config,
            memory.store,
            context=MemorySearchToolContext(
                clock=self._clock,
                session_visibility=self._session_visibility,
                source_policy=self._source_policy,
            ),
            agent_session_key=session.session_key,
            active_project_keys=self._active_project_keys,
            runtime_identity=self._identity,
            dreaming_enabled=recording,
            dreaming_timezone=self._timezone,
            recall_origins=(memory.store.revision_fence.ledger if memory.store.revision_fence is not None else None),
            on_event=on_event,
        )
        if tool is None:
            raise MemoryToolError(
                "Memory is disabled for this agent. Enable memory search for this agent, then retry.",
                tool=MEMORY_SEARCH_TOOL_NAME,
            )
        # The registered tool owns acquisition, owner validation and its complete
        # JSON carrier. The kit's established API returns those actual details.
        result = tool.execute(MEMORY_SEARCH_TOOL_NAME, args)["details"]
        # Keep HostKit's established settled-state dispatch boundary. The
        # standalone model-facing factory leaves persistence off its reply path.
        tool.wait_for_recalls()
        if events and automatic is not None:
            automatic.after_search(events)
        return result

    def before_turn(
        self,
        session: SessionState,
        *,
        runtime_context: str | None = None,
        run_kind: BootstrapContextRunKind | None = None,
        context_mode: BootstrapContextMode = "full",
        has_bootstrap_file_access: bool = False,
        offer_tools: bool = True,
        ensure: bool = True,
        dated_daily_notes: bool = False,
        allow_project_recall: bool = True,
        intent_audience: IntentAudience | None = None,
        user_text: str | None = None,
    ) -> TurnContext:
        """The system prompt, runtime block and tools of one turn.

        Runs :meth:`ensure` first unless ``ensure=False`` (an inspector, or a host that already
        ran it for this turn), then ``build_workspace_context`` for the session and the Memory
        Recall section for the offered tools (none for the minimal kinds, none with
        ``offer_tools=False``). ``run_kind`` defaults from the session kind. A direct session with active projects can add
        trusted project facts from the current index within a one-second budget. Pass the returned ``session`` to
        ``after_turn`` only for a turn that completed.
        """
        if run_kind not in _RUN_KINDS:
            raise ValueError(f"run_kind must be default, heartbeat or cron, got {run_kind!r}")
        if context_mode not in _CONTEXT_MODES:
            raise ValueError(f"context_mode must be full or lightweight, got {context_mode!r}")
        workspace_init = self.ensure() if ensure else None
        workspace = self._workspace_context(
            session,
            run_kind=run_kind,
            context_mode=context_mode,
            has_bootstrap_file_access=has_bootstrap_file_access,
        )
        audience = self._intent_audience(session, intent_audience) if run_kind in (None, "default") else None
        tools = tuple(self.tools(dated_daily_notes=dated_daily_notes, intent_audience=audience)) if offer_tools else ()
        reminders = self.matching_reminders(session, user_text, audience)
        memory_recall = (
            ()
            if session.kind in MINIMAL_PROMPT_KINDS
            else tuple(
                build_prompt_section(
                    {tool["name"] for tool in tools},
                    citations_mode=self._memory.config.citation_mode,
                )
            )
        )
        project_memory = ""
        if (self._active_project_keys and allow_project_recall and context_mode == "full"
                and session.kind in {"main", "direct"} and not is_incognito_session_key(session.session_key)
                and resolve_session_agent_id(session.session_key, self._memory.config.agent_id) == self._memory.config.agent_id
                and self._memory.store.flags.memory and offer_tools
                and (self._source_policy is None or "memory" in self._source_policy.get("searchSources", ()))):
            from memory_remains.host.project_recall import prepare_project_memory

            project_memory = prepare_project_memory(self._memory.store, self._active_project_keys)
        # Upstream puts the memory section before the workspace sections (system-prompt.ts:1059).
        system_prompt = "\n\n".join(
            part
            for part in ("\n".join(memory_recall).strip(), workspace.prompt_text.strip(), project_memory.strip())
            if part
        )
        runtime_text = runtime_context.strip() if runtime_context else ""
        return TurnContext(
            session=replace(
                session,
                seen_truncation_signatures=tuple(
                    workspace.prompt_warning.warning_signatures_seen
                ),
                completed_bootstrap_turn=(
                    session.completed_bootstrap_turn or workspace.record_completed_bootstrap_turn
                ),
            ),
            system_prompt=system_prompt,
            runtime_context=(
                build_runtime_context_system_context(runtime_text, identity=self._identity)
                if runtime_text
                else None
            ),
            tools=tools,
            memory_recall=memory_recall,
            workspace=workspace,
            workspace_init=workspace_init,
            project_memory=project_memory,
            prepend_context=reminders,
        )

    def repair_tool_calls(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        allowed_tool_names: Iterable[str] | None = None,
    ) -> ToolCallRepair:
        """Upstream's replay repair of the history's tool calls, for the next model call.

        A turn that failed between a tool-call reply and its tool results leaves calls
        without results; send ``repair_tool_calls(history).messages`` to the model instead of the
        history (upstream repairs the replayed history the same way at the start of each
        attempt, replay-history.ts:793,819) and keep the stored transcript as it is. Unchanged
        rows come back as the host's objects; a missing result becomes a synthetic error row
        with upstream's text. Reads no file and writes nothing.
        """
        return repair_tool_calls(messages, allowed_tool_names=allowed_tool_names)

    def after_turn(
        self,
        session: SessionState,
        *,
        transcript: Sequence[Mapping[str, Any]],
        usage: TurnUsage | None,
        context_window_tokens: int | None = None,
        transcript_bytes: int | None = None,
        redact: Callable[[str], str] | None = None,
        untrusted_turn: bool | Callable[[], bool] = False,
        assert_current: Callable[[], None] | None = None,
        transcript_events: Sequence[Mapping[str, Any]] | None = None,
        prompt_for_estimate: str = "",
        memory_flush_writable: bool = True,
        is_cli: bool = False,
    ) -> TurnRecord:
        """Record a completed turn and decide the memory flush.

        OpenClaw decides the flush after a delivered reply in session maintenance
        (src/auto-reply/reply/agent-runner-result-complete.ts:288, agent-runner-maintenance.ts),
        with ``promptForEstimate: ""`` (src/agents/session-maintenance/run.ts:218-232).
        Fresh totals do not read transcript usage when that estimate is empty. Stale totals
        recover provider usage and projected trailing messages from ``transcript_events``
        (or ``transcript`` wrapped as message events). ``context_window_tokens`` defaults to
        :data:`DEFAULT_CONTEXT_WINDOW_TOKENS`; without ``transcript_bytes`` the transcript-size
        gate stays off. Heartbeat sessions never flush. A due flush first creates its empty
        target (``ensure_memory_flush_target_file``, agent-runner-memory.ts:1447-1451), then
        returns the :class:`~memory_remains.host.flush.FlushRequest` over ``transcript``, the host's
        visible messages of the session. The kit keeps no pending-flush state: the host runs the
        session's next ``after_turn`` only after that request's ``complete`` (or after abandoning
        it), as upstream serializes session maintenance per session key
        (src/agents/session-maintenance/coordinator.ts). ``redact`` maps the message of a target
        that cannot be created (``TurnRecord.flush_failure.error``), as
        ``FlushRequest.complete(redact=)`` does for a failed run. With an ``artifact_provenance``
        store the flush's appends record the daily note's trust; ``untrusted_turn`` (a bool, or a
        callable read at each write) marks the turn tainted or its sender not the owner, so the note
        is recorded ``untrusted`` and the dreaming ingestion and promotion treat it so.
        ``assert_current`` may raise when the host's flush authority is cancelled or stale; it
        is checked during target preparation, before handing off the request, at dispatch and
        before completion records a result. Its exception propagates without a failure strike.
        Supply a synchronous check that returns promptly; the host owns its authority state.
        """
        return self.prepare_flush(
            apply_turn_usage(session, usage),
            transcript=transcript,
            context_window_tokens=context_window_tokens, transcript_bytes=transcript_bytes,
            redact=redact, untrusted_turn=untrusted_turn, assert_current=assert_current,
            transcript_events=transcript_events, prompt_for_estimate=prompt_for_estimate,
            memory_flush_writable=memory_flush_writable, is_cli=is_cli,
        )

    def prepare_flush(
        self,
        session: SessionState,
        *,
        transcript: Sequence[Mapping[str, Any]] = (),
        context_window_tokens: int | None = None,
        transcript_bytes: int | None = None,
        transcript_events: Sequence[Mapping[str, Any]] | None = None,
        prompt_for_estimate: str = "",
        memory_flush_writable: bool = True,
        is_cli: bool = False,
        is_heartbeat: bool | None = None,
        redact: Callable[[str], str] | None = None,
        untrusted_turn: bool | Callable[[], bool] = False,
        assert_current: Callable[[], None] | None = None,
    ) -> TurnRecord:
        """Evaluate a persisted session's flush without recording a new model usage.

        This is the native maintenance admission path. Supply active context-eligible
        chronological ``transcript_events`` and their actual serialized ``transcript_bytes``
        from one host storage snapshot. If events are omitted, visible ``transcript`` messages
        are used for usage recovery. The host persists the returned session and serializes
        maintenance per session; this kit neither owns a turn queue nor guesses byte sizes.
        ``prompt_for_estimate`` is empty for maintenance, or the next input for a preflight
        projection. ``memory_flush_writable`` and ``is_cli`` describe the host runtime.
        """
        window = (
            context_window_tokens
            if context_window_tokens is not None
            else DEFAULT_CONTEXT_WINDOW_TOKENS
        )
        recorded = session
        entry = dict(recorded.entry)
        heartbeat = recorded.kind == "heartbeat" if is_heartbeat is None else is_heartbeat
        skip = resolve_memory_flush_runtime_skip(
            entry=entry, session_key=recorded.session_key,
            memory_flush_writable=memory_flush_writable, is_heartbeat=heartbeat, is_cli=is_cli,
        )
        if skip is not None:
            return TurnRecord(session=recorded, flush_plan=None, flush_decision=skip)
        plan = self._flush_plan(window)
        events = transcript_events if transcript_events is not None else tuple(
            {"type": "message", "message": dict(message)} for message in transcript
        )
        accounting = resolve_memory_flush_runtime_accounting(
            entry=entry, plan=plan, context_window_tokens=window,
            transcript_events=events, transcript_byte_size=transcript_bytes,
            prompt_for_estimate=prompt_for_estimate, session_key=recorded.session_key,
            identity=self._identity,
        )
        decision = accounting.decision
        entry = accounting.entry if accounting.entry is not None else entry
        recorded = replace(recorded, entry=entry)
        if not decision.should_flush:
            return TurnRecord(session=recorded, flush_plan=plan, flush_decision=decision)
        # Re-resolve the date at preparation. Admission and the write may straddle midnight.
        plan = self._flush_plan(window)
        if plan is None:
            return TurnRecord(session=recorded, flush_plan=None,
                              flush_decision=MemoryFlushTriggerDecision(False, "disabled"))
        authority_error: BaseException | None = None

        def check_current() -> None:
            nonlocal authority_error
            if assert_current is not None:
                try:
                    assert_current()
                except BaseException as error:
                    authority_error = error
                    raise

        try:
            ensure_memory_flush_target_file(
                self._root, plan.relative_path, assert_current=check_current, identity=self._identity
            )
        except (UnsafeMemoryPathError, OSError) as error:
            if error is authority_error:
                raise
            if authority_error is not None:
                raise authority_error from error
            # A failed flush preparation is a failed flush (agent-runner-memory.ts recordFailure).
            failure = record_memory_flush_failure(entry, error=error, redact=redact)
            return TurnRecord(
                session=replace(recorded, entry=failure.entry),
                flush_plan=plan,
                flush_decision=decision,
                flush_failure=failure,
            )
        return TurnRecord(
            session=recorded,
            flush_plan=plan,
            flush_decision=decision,
            flush=self._flush_request(
                recorded,
                plan,
                transcript,
                reason=decision.reason,
                untrusted=untrusted_turn,
                assert_current=assert_current,
            ),
        )

    def request_flush(
        self,
        session: SessionState,
        *,
        transcript: Sequence[Mapping[str, Any]],
        untrusted_turn: bool | Callable[[], bool] = False,
        assert_current: Callable[[], None] | None = None,
    ) -> FlushRequest | None:
        """A flush run now, outside the token gate: a memory-remains extension (decision Q6).

        Upstream has no forced flush; this serves a host action such as the Lab's ``/flush``.
        It leaves the token snapshot alone and keeps the guards a forced run must not skip:
        incognito and heartbeat sessions never flush, and a compaction cycle that already flushed (or failed
        three times) returns ``None`` (``has_already_flushed_for_current_compaction``). Otherwise
        it is the request ``after_turn`` builds for a due flush, with reason ``forced``. A target
        that cannot be created raises (``UnsafeMemoryPathError``, ``OSError``) and records
        nothing. ``assert_current`` has the same cancellation checks as :meth:`after_turn`.
        """
        if resolve_memory_flush_runtime_skip(
            entry=session.entry, session_key=session.session_key, is_heartbeat=session.kind == "heartbeat",
        ) or has_already_flushed_for_current_compaction(dict(session.entry)):
            return None
        plan = self._flush_plan(DEFAULT_CONTEXT_WINDOW_TOKENS)
        if plan is None:
            return None
        authority_error: BaseException | None = None

        def check_current() -> None:
            nonlocal authority_error
            if assert_current is not None:
                try:
                    assert_current()
                except BaseException as error:
                    authority_error = error
                    raise

        try:
            ensure_memory_flush_target_file(
                self._root, plan.relative_path, assert_current=check_current, identity=self._identity
            )
        except BaseException as error:
            if authority_error is not None and error is not authority_error:
                raise authority_error from error
            raise
        return self._flush_request(
            session,
            plan,
            transcript,
            reason=_FORCED_FLUSH_REASON,
            untrusted=untrusted_turn,
            assert_current=assert_current,
        )

    def on_new_session(
        self,
        ending: SessionState,
        *,
        command: Literal["new", "reset"],
        session_id: str,
        transcript: Sequence[Mapping[str, Any]] | None = None,
        session_file: str | os.PathLike[str] | None = None,
        text: str | None = None,
        source: str | None = None,
        slug_generator: SlugGenerator | None = None,
        redactor: Callable[[str], str] | None = None,
        has_bootstrap_file_access: bool = False,
    ) -> NewSession:
        """Handle ``/new`` or ``/reset``: save the ending session, then prepare the reset turn.

        ``save_session_memory`` of the ending session's ``transcript`` or ``session_file`` (the
        session-memory hook, raw recent lines unless ``redactor`` maps them), a reindex so
        ``memory_search`` finds the file, :meth:`ensure` (upstream's ensure runs before the
        reset reply, get-reply.ts:443-448), and for a bare command (blank ``text``) the reset
        prompt with the startup context (session-reset-prompt.ts, startup-context.ts). The saved
        file is written first, so the startup context can quote it. The host sends
        ``reset.model_prompt`` through :meth:`before_turn` and records
        ``reset.transcript_prompt``. The kit's optional ``artifact_provenance`` store records
        the ending projection's trust before the saved file is published.
        """
        if command not in ("new", "reset"):
            raise ValueError(f"command must be 'new' or 'reset', got {command!r}")
        now = self._clock()
        saved = save_session_memory(
            self._root,
            session_key=ending.session_key,
            session_id=ending.session_id,
            incognito=ending.entry.get("incognito") is True,
            session_file=session_file,
            messages=transcript,
            source=source,
            now_ms=now,
            timezone=self._timezone,
            slug_generator=slug_generator,
            redactor=redactor,
            artifact_provenance=self._artifact_provenance,
        )
        if saved is not None:
            self._refresh_owned_index()
            if self._memory._dreaming is not None:
                self._memory._dreaming.request()
        workspace_init = self.ensure()
        reset = None
        if not (text and text.strip()):
            state = resolve_bare_session_reset_prompt_state(
                self._root,
                now_ms=now,
                timezone=self._timezone,
                time_format=self._time_format,
                layout=self._layout,
                is_primary_run=ending.kind != "subagent",
                has_bootstrap_file_access=has_bootstrap_file_access,
            )
            startup = (
                build_startup_context(self._root, now_ms=now, timezone=self._timezone)
                if state.should_prepend_startup_context and should_apply_startup_context(command)
                else None
            )
            reset = ResetTurn(
                model_prompt="\n\n".join(part for part in (startup, state.prompt) if part),
                transcript_prompt=format_session_reset_transcript_prompt(command, self._identity),
                bootstrap_mode=state.bootstrap_mode,
                startup_context=startup,
                prompt=state.prompt,
            )
        successor = SessionState.new(session_key=ending.session_key, session_id=session_id, kind=ending.kind)
        if ending.entry.get("incognito") is True:
            successor = replace(successor, entry={**successor.entry, "incognito": True})
        return NewSession(
            session=successor,
            saved=saved,
            workspace_init=workspace_init,
            reset=reset,
        )

    def agent_activity(self, session: SessionState):
        """Count work outside the SDK session runners until the context exits."""
        from memory_remains.host.agent_activity import agent_activity

        agent = self._memory.config.agent_id
        if resolve_session_agent_id(session.session_key, agent) != normalize_session_agent_id(agent):
            raise ValueError("The session belongs to a different agent")
        return agent_activity(self._root, agent, session.session_key)

    def heartbeat_scheduler(
        self, session: SessionState, *, reply: Callable[[HeartbeatRun], str | None],
        send: Callable[[str], object] | None = None,
        is_agent_busy: Callable[[], bool] | None = None,
    ) -> HeartbeatScheduler:
        """Prepare a worker for the scheduled checks of this session.

        Use the scheduler as a context manager or call start() and close() explicitly.
        All callbacks run synchronously on its worker thread.
        """
        return HeartbeatScheduler(self, session, reply=reply, send=send, is_agent_busy=is_agent_busy)

    def heartbeat_prompt(
        self,
        session: SessionState,
        *,
        source: str | None = None,
        reason: str | None = None,
        context_mode: BootstrapContextMode = "full",
        runtime_context: str | None = None,
        offer_tools: bool = True,
        schedule_now_ms: int | None = None,
        ensure: bool = True,
        every: str | None = None,
        main_queue_size: int = 0,
        pending_events: Sequence[HeartbeatSystemEvent] = (),
        can_relay_to_user: bool = False,
        scheduled_every_ms: int | None = None,
        prompt: str | None = None,
        use_response_tool: bool = False,
    ) -> HeartbeatRun:
        """Prepare one heartbeat run the host's scheduler decided to start now.

        The due automation jobs at ``schedule_now_ms`` (the scheduler's instant, default the kit
        clock) become the turn's scheduled tasks when they are heartbeat tasks; other due jobs
        are the host's (``host_jobs``). ``prepare_heartbeat_turn`` builds the message from the
        monitor scratch (its ``Current time:`` line uses the kit clock). Unless the turn is
        skipped, the context is :meth:`before_turn` with run kind ``heartbeat`` (upstream runs
        heartbeats in the main session under that run kind), ``offer_tools`` and ``ensure``
        (``False`` for a preview that never completes the run: no workspace write). For host-owned
        queues pass their main-lane size, selected session occurrences and any scheduled cadence.
        The run can dispatch the host model and transport. On completion remove only the returned
        occurrence IDs from that session. Tool calls of
        the run go through :meth:`dispatch` with ``run.session``.
        """
        agent_id = self._memory.config.agent_id
        started_at = schedule_now_ms if schedule_now_ms is not None else self._clock()
        due = due_automation_jobs(self._automation_store.list_jobs(agent_id=agent_id), started_at)
        return self._prepare_heartbeat_run(
            session, due=due, started_at=started_at, source=source, reason=reason, context_mode=context_mode,
            runtime_context=runtime_context, offer_tools=offer_tools, ensure=ensure,
            every=every, main_queue_size=main_queue_size, pending_events=pending_events,
            can_relay_to_user=can_relay_to_user, scheduled_every_ms=scheduled_every_ms,
            prompt=prompt, use_response_tool=use_response_tool,
        )

    def heartbeat_task_prompt(
        self, session: SessionState, job_id: str, *, schedule_now_ms: int | None = None,
        ensure: bool = True,
    ) -> HeartbeatRun | None:
        """Prepare the individually scheduled memory task if its stored job is due.

        Hosts calling from a single-job scheduler receive just that task, even when
        another task is due at the same instant. Use the returned run's session for
        tool dispatch, then call its ``complete`` after the model settles. The host
        retains ownership of scheduler admission and of concurrent executions.
        """
        started_at = self._clock() if schedule_now_ms is None else schedule_now_ms
        jobs = self._automation_store.list_jobs(agent_id=self._memory.config.agent_id)
        due = [job for job in due_automation_jobs(jobs, started_at)
               if job.id == job_id and is_heartbeat_task_job(job)]
        if not due:
            return None
        wake = ScheduledHeartbeatWake(due[0])
        return self._prepare_heartbeat_run(
            session, due=due, started_at=started_at, source="interval", reason=wake.reason, context_mode="full",
            runtime_context=None, offer_tools=True, ensure=ensure, scheduled_wake=wake,
        )

    def run_heartbeat_task(
        self, session: SessionState, job_id: str, heartbeat: Callable[[HeartbeatRun], Mapping[str, Any]], *,
        forced: bool = False, schedule_now_ms: int | None = None, ensure: bool = True,
    ) -> dict[str, Any]:
        """Reserve an explicit task and pass its prepared turn to the host heartbeat runner.

        The host returns a settlement with status ran, skipped or failed. A
        skipped/failed settlement includes its reason. This method owns recording
        the completion, including the future slot of a forced one-shot run.
        """
        store = self._automation_store
        if not hasattr(store, "claim_heartbeat_task") or not hasattr(store, "complete_claimed_job"):
            raise TypeError("the automation store must support durable heartbeat task reservations")
        at = self._clock() if schedule_now_ms is None else schedule_now_ms
        claim = store.claim_heartbeat_task(self._memory.config.agent_id, job_id, at, forced=forced)
        if isinstance(claim, str):
            return {"ok": True, "ran": False, "reason": claim}
        wake = ScheduledHeartbeatWake(claim)
        run = None
        try:
            run = self._prepare_heartbeat_run(
                session, due=[claim], started_at=at, source="interval", reason=wake.reason, context_mode="full",
                runtime_context=None, offer_tools=True, ensure=ensure, scheduled_wake=wake,
            )
            result = heartbeat(run)
            disposition = result["status"]
            if disposition not in {"ran", "skipped", "failed"}:
                raise ValueError("invalid heartbeat settlement")
            state = {"ran": "ok", "skipped": "skipped", "failed": "error"}[disposition]
            error = None if disposition == "ran" else format_error_message(
                f"heartbeat {disposition}: {result['reason']}"
            )
        except Exception as exc:
            state, error = "error", format_error_message(exc)
        ended = self._clock() if schedule_now_ms is None else at
        completed = record_automation_job_run(
            claim, started_at_ms=at, ended_at_ms=ended, status=state, error=error, forced=forced,
            delivered=run.delivered if run is not None else None,
        )
        store.complete_claimed_job(claim, completed)
        return {"ok": True, "ran": True}

    def _prepare_heartbeat_run(
        self, session: SessionState, *, due: list[AutomationJob], started_at: int,
        source: str | None, reason: str | None, context_mode: BootstrapContextMode,
        runtime_context: str | None, offer_tools: bool, ensure: bool,
        scheduled_wake: ScheduledHeartbeatWake | None = None,
        every: str | None = None,
        main_queue_size: int = 0,
        pending_events: Sequence[HeartbeatSystemEvent] = (),
        can_relay_to_user: bool = False,
        scheduled_every_ms: int | None = None,
        prompt: str | None = None,
        use_response_tool: bool = False,
    ) -> HeartbeatRun:
        agent_id = self._memory.config.agent_id
        store = self._automation_store
        payload = scheduled_wake.job.agent_turn if scheduled_wake else None
        if payload and not payload.get("skipIfScratchEmpty"):
            scratch, scratch_owner = HeartbeatScratchState(), None
        else:
            scratch, scratch_owner = resolve_heartbeat_store_scratch(store, agent_id)
        if payload and scheduled_wake:
            if payload.get("skipIfScratchEmpty") and (
                not scratch_owner or scratch_owner.job_id != scheduled_wake.job.id
                or scratch_owner.generation != scheduled_wake.job.runtime_state.get("runningMonitorGeneration")
            ):
                raise RuntimeError("The scheduled monitor no longer owns this checklist")
            prompt = payload["message"]
        turn = prepare_heartbeat_turn(
            now_ms=self._clock(),
            scratch=scratch,
            scheduled_tasks=heartbeat_scheduled_tasks(due),
            source=source, every=every, main_queue_size=main_queue_size,
            pending_events=pending_events, can_relay_to_user=can_relay_to_user,
            scheduled_every_ms=scheduled_every_ms, prompt=prompt, use_response_tool=use_response_tool,
            reason=reason,
            timezone=self._timezone,
            time_format=self._time_format,
        )
        in_turn = {task.job_id for task in turn.scheduled_tasks}
        if payload and scheduled_wake:
            in_turn.add(scheduled_wake.job.id)
        context = (
            None
            if turn.skip_reason
            else self.before_turn(
                session,
                runtime_context=runtime_context,
                run_kind="heartbeat",
                context_mode=context_mode,
                offer_tools=offer_tools,
                ensure=ensure,
            )
        )
        return HeartbeatRun(
            session=context.session if context is not None else session,
            turn=turn,
            jobs=tuple(job for job in due if job.id in in_turn),
            host_jobs=tuple(job for job in due if job.id not in in_turn),
            context=context,
            transcript_prompt=self._identity.heartbeat_transcript_prompt,
            started_at_ms=started_at,
            store=store,
            agent_id=agent_id,
            scratch_owner=scratch_owner,
            scheduled_wake=scheduled_wake,
            scratch_revision=scratch.current_revision,
            owned_scratch=bool(payload or getattr(store, "heartbeat_ownership_enabled", False)),
        )

    def _flush_plan(self, context_window_tokens: int) -> MemoryFlushPlan | None:
        return build_memory_flush_plan_from_config(
            workspace_dir=self._root,
            now_ms=self._clock(),
            cfg={"agents": {"defaults": {
                "userTimezone": self._flush_timezone,
                "compaction": {"memoryFlush": self._flush_config},
            }}},
            context_window_tokens=context_window_tokens,
            time_format=self._time_format,
        )

    def _flush_request(
        self,
        session: SessionState,
        plan: MemoryFlushPlan,
        transcript: Sequence[Mapping[str, Any]],
        *,
        reason: str,
        untrusted: bool | Callable[[], bool] = False,
        assert_current: Callable[[], None] | None = None,
    ) -> FlushRequest:
        count = session.entry.get("compactionCount")
        messages = self._flush_messages(session, plan, transcript)
        if assert_current is not None:
            assert_current()
        return FlushRequest(
            self._memory,
            session_id=session.session_id,
            compaction_count=0 if count is None else count,
            target=plan.relative_path,
            model=plan.model,
            reason=reason,
            messages=messages,
            provenance=self._artifact_provenance,
            untrusted=untrusted,
            session_key=session.session_key,
            assert_current=assert_current,
            read_tool=self._flush_read_tool,
            read_dispatch=self._flush_read_dispatch,
            index_refresh=lambda: self._refresh_flush_index(forced=reason == _FORCED_FLUSH_REASON),
            agent_id=session.session_key.split(":")[1]
            if session.session_key.startswith("agent:") else "main",
            maintenance=reason != _FORCED_FLUSH_REASON,
        )

    def _flush_messages(
        self,
        session: SessionState,
        plan: MemoryFlushPlan,
        transcript: Sequence[Mapping[str, Any]],
    ) -> tuple[dict[str, str], ...]:
        # The flush turn is a full non-interactive run (bootstrap mode none) whose extra system
        # prompt is the flush system prompt under ## Conversation Context
        # (agent-runner-memory.ts:1452-1454, system-prompt.ts:1254-1257). It offers no memory
        # tools, so no Memory Recall section; only the text of user and assistant rows is
        # replayed (a content list gives its text blocks).
        context = self._workspace_context(session, is_interactive_user_facing=False)
        system = "\n\n".join(
            part
            for part in (
                context.prompt_text.strip(),
                f"{CONVERSATION_CONTEXT_HEADER}\n{plan.system_prompt}",
            )
            if part
        )
        rows = ((row.get("role"), resolve_message_text(row.get("content"))) for row in transcript)
        return (
            {"role": "system", "content": system},
            *(
                {"role": role, "content": text}
                for role, text in rows
                if role in ("user", "assistant") and text
            ),
            {"role": "user", "content": plan.prompt},
        )

    def _workspace_context(
        self,
        session: SessionState,
        *,
        run_kind: BootstrapContextRunKind | None = None,
        context_mode: BootstrapContextMode = "full",
        has_bootstrap_file_access: bool = False,
        is_interactive_user_facing: bool = True,
    ) -> WorkspaceContext:
        return build_workspace_context(
            self._root,
            layout=self._layout,
            session_kind=session.kind,
            run_kind=run_kind,
            context_mode=context_mode,
            active_project_keys=self._active_project_keys or (),
            context_injection=self._context_injection,
            has_completed_bootstrap_turn=session.completed_bootstrap_turn,
            is_interactive_user_facing=is_interactive_user_facing,
            has_bootstrap_file_access=has_bootstrap_file_access,
            max_chars=self._bootstrap_max_chars,
            total_max_chars=self._bootstrap_total_max_chars,
            truncation_warning_mode=self._truncation_warning_mode,
            seen_truncation_signatures=session.seen_truncation_signatures,
            identity=self._identity,
            artifact_provenance=self._artifact_provenance,
        )
