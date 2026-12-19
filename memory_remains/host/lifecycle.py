"""An SDK host's serialized conversation, persistence and publication boundary.

This is a stronger synchronous-publication host policy than the pinned native
background search refresh. It is not an assertion of native host equivalence,
cross-process writer custody, or an exactly-once provider transaction.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import ExitStack, nullcontext
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, replace
import json
import inspect
import os
import socket
from pathlib import Path
import threading
from typing import Any, Literal
from uuid import uuid4

from memory_remains.bootstrap._js import js_trim
from memory_remains.compaction_replay import CompactionTracker, build_openai_responses_reasoning_replay_metadata
from memory_remains.config import MemoryConfig
from memory_remains.workspace import workspace_index_lock
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.consolidation.file_lock import pid_definitely_dead, process_start_time
from memory_remains.curation import APPEND_DAILY_NOTE, CURATION_OPERATIONS
from memory_remains.host.agent_activity import agent_activity
from memory_remains.host.flush import FlushOutcome, FlushRequest
from memory_remains.host.kit import MINIMAL_PROMPT_KINDS, HostKit, TurnContext
from memory_remains.host.recovery_history import recovered_session_messages
from memory_remains.host.session import SessionState, TurnUsage, apply_turn_usage
from memory_remains.memory_write_provenance import _observe_memory_write_entry
from memory_remains.model_prompt import ModelPrompt, RuntimePromptInput, serialize_model_tool_json
from memory_remains.model_tool_result import prepare_session_tool_result
from memory_remains.queued_user import merge_text as merge_queued_user_text, trailing_user
from memory_remains.responses_converter import build_responses_transport_input
from memory_remains.responses_egress import OPENAI_RESPONSES_APIS
from memory_remains.session_catalog import MemorySessionCatalog, normalize_session_agent_id
from memory_remains.session_entry import _collect_raw_session_text
from memory_remains.session_transcript_append import message_idempotency_key, resolve_message_append_parent, timestamp_ms_to_iso
from memory_remains.transcript_tree import select_visible_transcript_events
from memory_remains.standing_intents import IntentAudience
from memory_remains.session_visibility import is_incognito_session_key, resolve_session_agent_id
from memory_remains.tools.common import format_error_message
from memory_remains.turn_tool_dispatch import TurnTool, TurnToolDispatcher
from memory_remains.turn_trust import (
    TurnTrust, build_tool_execution_error_result, build_tool_result_message,
)

_STATE = "sdkHostLifecycle"
_KEEP_PUBLICATION = object()
_ENTRY_FIELDS = ("sessionId", "compactionCount", "totalTokens", "totalTokensFresh",
                 "totalTokensVersion", "memoryFlush")


InterruptedPublicationPolicy = Literal["require-acknowledgment", "openclaw"]


def _validate_interrupted_publication(policy: InterruptedPublicationPolicy) -> InterruptedPublicationPolicy:
    if policy not in ("require-acknowledgment", "openclaw"):
        raise ValueError("interrupted_publication must be 'require-acknowledgment' or 'openclaw'")
    return policy


def _writer_process() -> dict[str, Any]:
    owner = {"host": socket.gethostname(), "pid": os.getpid(), "start": process_start_time(os.getpid())}
    try:
        owner["machine"] = Path("/etc/machine-id").read_text().strip()
    except OSError:
        pass
    try:
        owner["boot"] = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        owner["namespace"] = os.readlink("/proc/self/ns/pid")
    except OSError:
        pass
    return owner


def _assert_writer_stopped(auxiliary: Mapping[str, Any]) -> None:
    if "activeMemoryPublicationProcess" not in auxiliary:
        return
    owner = auxiliary["activeMemoryPublicationProcess"]
    here = _writer_process()
    # Our foreground and managed workers all acquire this same session's
    # process lane. By the time it can be reacquired, their sources have joined.
    if owner == here:
        return
    if (isinstance(owner, dict) and owner.get("host") == here["host"]
            and owner.get("machine") == here.get("machine")
            and type(owner.get("pid")) is int and 0 < owner["pid"] <= 2**31 - 1):
        if owner.get("machine") and owner.get("boot") and here.get("boot") and owner["boot"] != here["boot"]:
            return
        if owner.get("boot") == here.get("boot") and owner.get("namespace") == here.get("namespace"):
            started = process_start_time(owner["pid"])
            if (pid_definitely_dead(owner["pid"]) or
                    (type(owner.get("start")) is int and started is not None and owner["start"] != started)):
                return
    raise RuntimeError("A memory publication writer may still be active")


@dataclass(frozen=True)
class HostTurnFailure:
    phase: str
    error_type: str
    message: str
    committed: bool = False
    publication: Literal["committed", "uncertain"] | None = None


@dataclass(frozen=True)
class HostModelResult:
    """The host model callback's terminal facts; messages are recorded as emitted."""

    usage: TurnUsage | None = None
    payloads: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class HostTurnOutcome:
    turn_id: str
    session: SessionState
    messages: tuple[dict[str, Any], ...]
    appends: tuple[dict[str, Any], ...]
    tools: tuple[dict[str, Any], ...]
    transcript_committed: bool
    memory_writes_committed: bool
    index_status: Literal["ready", "pending", "failed", "not-run"]
    failures: tuple[HostTurnFailure, ...] = ()
    flush: FlushOutcome | None = None
    cancelled: bool = False
    payloads: tuple[Mapping[str, Any], ...] = ()
    memory_publication: Literal["none", "committed", "uncertain"] = "none"

    @property
    def ready(self) -> bool:
        return (self.index_status == "ready" and not self.failures and not self.cancelled
                and self.memory_publication != "uncertain")


@dataclass
class _Lane:
    loop: asyncio.AbstractEventLoop
    lock: asyncio.Lock
    reservations: int = 0


@dataclass
class _RunCapture:
    state: SessionState
    appends: list[dict[str, Any]]
    receipts: list[dict[str, Any]]
    messages: list[dict[str, Any]]
    accepted: bool = False
    flush: FlushOutcome | None = None
    payloads: tuple[Mapping[str, Any], ...] = ()
    memory_publication: Literal["none", "committed", "uncertain"] = "none"
    maintenance_phase: str | None = None


@dataclass
class _DispatchReservation:
    call: dict[str, Any]
    receipt: dict[str, Any]
    started: bool = False
    rejected: bool = False
    released: bool = False


_lanes: dict[tuple[str, str, str], _Lane] = {}
_lanes_guard = threading.Lock()


@dataclass
class _Admission:
    key: tuple[str, str, str]
    active: bool = True


_current_lanes: ContextVar[tuple[_Admission, ...]] = ContextVar("host_session_lifecycle_lanes", default=())


async def _acquire_lane(key: tuple[str, str, str]) -> Callable[[], None]:
    loop = asyncio.get_running_loop()
    with _lanes_guard:
        lane = _lanes.get(key)
        if lane is not None and lane.loop is not loop:
            raise RuntimeError("This session has an active owner in another event loop")
        if lane is None:
            lane = _Lane(loop, asyncio.Lock())
            _lanes[key] = lane
        lane.reservations += 1
    try:
        await lane.lock.acquire()
    except BaseException:
        with _lanes_guard:
            lane.reservations -= 1
            if not lane.reservations:
                _lanes.pop(key, None)
        raise

    def release() -> None:
        lane.lock.release()
        with _lanes_guard:
            lane.reservations -= 1
            if not lane.reservations:
                _lanes.pop(key, None)

    return release


def _failure(phase: str, error: BaseException, *, committed: bool = False) -> HostTurnFailure:
    return HostTurnFailure(phase, type(error).__name__, format_error_message(error), committed)


def _model_result(value: HostModelResult | None) -> HostModelResult:
    if value is None:
        return HostModelResult()
    if not isinstance(value, HostModelResult):
        raise TypeError("A host model callback must return HostModelResult or None")
    if value.usage is not None and not isinstance(value.usage, TurnUsage):
        raise TypeError("Model usage must be TurnUsage or None")
    if not isinstance(value.payloads, tuple) or any(not isinstance(payload, Mapping) for payload in value.payloads):
        raise TypeError("Model payloads must be a tuple of mappings")
    return value


def _result_message_payload(result: Any, *, model_json: bool = False) -> dict[str, Any]:
    """Adapt the SDK's mapping receipts to the ordinary agent-result owner.

    Native-shaped content/details pass unchanged. The SDK curation extension
    has a mapping receipt instead: its complete mapping becomes model-visible
    text and details. The original receipt is also retained in the outcome.
    """
    if not isinstance(result, Mapping):
        raise TypeError("Registered host tools must return a mapping receipt")
    if "content" in result:
        return dict(result)
    text = (serialize_model_tool_json(result) if model_json else json.dumps(
        result, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    return {"content": [{"type": "text", "text": text}], "details": deepcopy(dict(result))}


class HostTurn:
    """One admitted model callback's actual context, messages and tools.

    Record each assistant message before dispatching its tool calls. Both
    dispatch methods persist the actual result message. ``dispatch_async``
    reserves the synchronous source before scheduling a worker thread.
    ``dispatch`` also protects sources invoked through a host's own thread pool.
    Late calls after callback completion are refused before their source runs.
    """

    def __init__(self, runner: HostSessionRunner, turn_id: str, session: SessionState,
                 context: TurnContext | None, messages: Sequence[Mapping[str, Any]],
                 trust: TurnTrust, *, flush: FlushRequest | None = None,
                 publication_turn_id: str | None = None,
                 projection_messages: Sequence[Mapping[str, Any]] | None = None,
                 model_prompt: ModelPrompt | None = None, context_window_tokens: int | None = None,
                 responses: bool = False, dated_daily_notes: bool = False,
                 intent_audience: IntentAudience | None = None) -> None:
        self._runner = runner
        self.turn_id = turn_id
        self._publication_turn_id = publication_turn_id or turn_id
        self.session = session
        self.context = context
        self.flush_request = flush
        self.trust = trust
        self.cancel_requested = runner._cancel_requested
        self._messages = list(deepcopy(messages))
        self._projection_messages = list(deepcopy(projection_messages if projection_messages is not None else messages))
        self._model_prompt = model_prompt
        self._responses = responses
        self._context_window_tokens = context_window_tokens
        self._appends: list[dict[str, Any]] = []
        self._receipts: list[dict[str, Any]] = []
        self._guard = threading.RLock()
        sources = runner.kit._curation_index_sources
        # A full curated refresh also snapshots the transcript. Take the workspace
        # lock first so a returning tool cannot change that input before publication.
        self._transcript_guard = (workspace_index_lock(runner.kit.memory.workspace.root)
                                  if flush is None and (sources is None or "sessions" in sources)
                                  else nullcontext())
        self._open = True
        self._active = 0
        self._waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Future]] = []
        self._pending: dict[str, dict[str, Any]] = {}
        self._completed_calls: set[str] = set()
        self._counter = 0
        if flush is None:
            specs = context.tools if context is not None else runner.kit.tools(dated_daily_notes=dated_daily_notes)
            self._publication_tools = frozenset(spec["name"] for spec in specs
                if spec["name"] in CURATION_OPERATIONS)
            observer = trust.write_observer(store=runner.artifact_provenance,
                mutation_root=runner.kit.memory.workspace.root, workspace_dir=runner.kit.memory.workspace.root,
                session_id=session.session_id, session_key=session.session_key, now=runner._clock)
            tools = [TurnTool(spec["name"], lambda _id, args, name=spec["name"]:
                runner.kit.dispatch(name, args, session=session, write_provenance=observer,
                                    dated_daily_notes=dated_daily_notes, intent_audience=intent_audience)) for spec in specs]
            tools.extend(runner.extra_tools)
            self.tools = tuple(deepcopy(specs))
        else:
            self._publication_tools = frozenset()
            tools = [TurnTool(spec["name"], lambda _id, args, name=spec["name"]: flush.dispatch(name, args))
                     for spec in flush.tools]
            self.tools = tuple(deepcopy(flush.tools))
        self._sources = {tool.name: tool.result_content_source for tool in tools}
        self._dispatcher = TurnToolDispatcher(trust, tools)

    @property
    def messages(self) -> list[dict[str, Any]]:
        with self._guard:
            return deepcopy(self._messages)

    @property
    def cancelled(self) -> bool:
        return self.cancel_requested.is_set()

    @property
    def model_prompt(self) -> ModelPrompt | None:
        """The admitted prompt's assembly receipts, separate from durable history."""
        return self._model_prompt

    def model_request(self) -> dict[str, Any]:
        """Return the actual system/tools/messages request for the host's provider.

        Runtime projection is transient. The established ``messages`` property
        and the catalog's continuation projection retain their existing APIs.
        """
        with self._guard:
            if not self._open:
                raise RuntimeError("The host turn is closed")
            if self._model_prompt is None:
                if self.context is None:
                    raise RuntimeError("A maintenance callback has no ordinary model prompt")
                self._model_prompt = self._runner._prepare_model_prompt(
                    "", RuntimePromptInput(), self.context, self.turn_id, self._context_window_tokens)
            return self._model_prompt.request(self._projection_messages)

    def _restore_provider_context(self, continuation):
        """Switch the active request to the newly committed branch while retaining admitted tool IDs."""
        with self._guard:
            self.session = _adopt_provider_compaction(self.session, continuation["instanceEntry"])
            owner = self._model_prompt
            messages, projection = self._runner._session_messages(continuation, responses=self._responses)
            self._messages = deepcopy(messages)
            self._projection_messages = deepcopy(projection)
            if owner is not None and owner.canonical_user is not None:
                positions = [i for i, row in enumerate(self._projection_messages) if row == owner.canonical_user]
                if len(positions) != 1:
                    raise RuntimeError("Recovery lost the admitted user message")
                owner.bound_user_index = positions[0]
                if owner.history_replay is not None:
                    owner.history_replay.prepare(self._projection_messages[:positions[0]])

    def _responses_history(self):
        if not self._open:
            raise RuntimeError("The host turn is closed")
        history = self._model_prompt.history_replay if self._model_prompt is not None else None
        if history is None or history.context.model.api != "openai-responses":
            raise ValueError("Configure an openai-responses history replay route for this turn")
        return history

    def responses_input(self) -> list[Any]:
        """Return the provider HTTP input for the admitted OpenAI Responses turn."""
        with self._guard:
            history = self._responses_history()
            return build_responses_transport_input(
                history.context.model, self.model_request(), history.replay_identity)

    def responses_compaction_tracker(self, assistant: dict[str, Any]) -> CompactionTracker:
        """Bind stream item events to this session before record_message persists the assistant.

        On output_item.added and output_item.done, supply the item and current
        assistant content length to the tracker's added and completed methods.
        """
        with self._guard:
            history = self._responses_history()
            if assistant.get("role") != "assistant":
                raise ValueError("Responses checkpoints belong to the emitted assistant")
            model = history.context.model
            metadata = build_openai_responses_reasoning_replay_metadata(model, history.replay_identity)
            return CompactionTracker(assistant, model, metadata)

    def record_message(self, message: Mapping[str, Any]) -> dict[str, Any]:
        """Persist one actual model-produced assistant record with owned trust."""
        with self._transcript_guard, self._guard:
            if not self._open:
                raise RuntimeError("The host turn is closed")
            self._runner._assert_identity()
            if not isinstance(message, Mapping) or message.get("role") != "assistant":
                raise ValueError("The model callback records assistant messages only")
            if "__openclaw" in message:
                raise ValueError("Model messages cannot supply trusted turn metadata")
            value = self.trust.stamp_assistant(deepcopy(dict(message)))
            content = value.get("content")
            calls = [block for block in content if isinstance(block, Mapping) and block.get("type") == "toolCall"] \
                if isinstance(content, list) else []
            new_ids = set()
            for call in calls:
                identifier = call.get("id")
                if (not isinstance(identifier, str) or not identifier or identifier in self._pending
                        or identifier in self._completed_calls or identifier in new_ids or not isinstance(call.get("name"), str)
                        or not isinstance(call.get("arguments"), Mapping)):
                    raise ValueError("A tool call needs a unique id, name and mapping arguments")
                new_ids.add(identifier)
            saved = self._record(value)
            for call in calls:
                self._pending[call["id"]] = deepcopy(dict(call))
            return saved

    def _record(self, message: dict[str, Any]) -> dict[str, Any]:
        runtime_message = deepcopy(message)
        if self._model_prompt is not None and runtime_message.get("role") == "toolResult":
            prepare_session_tool_result({"type": "message_end", "message": runtime_message})
        # Like the native transcript guard, stamp the actual run owner after
        # trust metadata is established and before its message is persisted.
        run_id = js_trim(self.turn_id)
        if self._model_prompt is not None and run_id and message.get("role") in {"assistant", "toolResult"}:
            metadata = message.get("__openclaw")
            message = {**message, "__openclaw": {
                **(dict(metadata) if isinstance(metadata, Mapping) else {}), "runId": run_id}}
        if self.flush_request is None:
            result = self._runner.catalog.append_message(
                self.session.session_id, message, session_key=self.session.session_key,
                event_id=f"{self.turn_id}:message:{self._counter}", now_ms=self._runner._clock(),
                cwd=str(self._runner.kit.memory.workspace.root))
            self._counter += 1
            self._appends.append(deepcopy(result))
            saved = result["message"]
        else:
            # A flush is private maintenance context, never a user transcript append.
            saved = deepcopy(message)
        self._messages.append(deepcopy(saved))
        self._projection_messages.append(deepcopy(runtime_message if self._model_prompt is not None else saved))
        return deepcopy(saved)

    def _reserve(self, tool_call_id: str, name: str, arguments: Mapping[str, Any]) -> _DispatchReservation:
        with self._guard:
            if not self._open:
                raise RuntimeError("The host turn is closed")
            if _memory_publication(self._receipts, None) == "uncertain":
                raise RuntimeError("A memory publication is uncertain; acknowledge the current files before another tool dispatch")
            call = self._pending.get(tool_call_id)
            if call is None or call["name"] != name or dict(call["arguments"]) != dict(arguments):
                raise ValueError("Dispatch must match a recorded assistant tool call")
            del self._pending[tool_call_id]
            self._completed_calls.add(tool_call_id)
            self._active += 1
            receipt = {"turnId": self.turn_id, "toolCallId": call["id"], "name": call["name"],
                       "arguments": deepcopy(call["arguments"]), "sourceExecuted": False,
                       "maintenance": self.flush_request is not None,
                       "memoryPublicationOwner": call["name"] in self._publication_tools,
                       "memoryMutationOwner": (call["name"] in self._publication_tools
                           or self.flush_request is not None and call["name"] == "write"),
                       "checkedMemoryPublicationOwner": (call["name"] in self._publication_tools
                           and call["name"] != APPEND_DAILY_NOTE),
                       "memoryProducerStarted": False, "sourceSettled": False}
            self._receipts.append(receipt)
            return _DispatchReservation(call, receipt)

    def _release_dispatch(self, reservation: _DispatchReservation) -> None:
        with self._guard:
            if reservation.released:
                return
            reservation.released = True
            reservation.receipt["sourceSettled"] = True
            self._active -= 1
            if self._active == 0:
                for loop, future in self._waiters:
                    loop.call_soon_threadsafe(_resolve, future)
                self._waiters.clear()

    def _reject_submission(self, reservation: _DispatchReservation, error: BaseException) -> None:
        with self._transcript_guard, self._guard:
            reservation.receipt["schedulingError"] = {
                "type": type(error).__name__, "message": str(error), "attributes": deepcopy(vars(error))}
            if reservation.started or reservation.released:
                # A submit implementation may fail after starting a worker.
                # That physical source retains custody and releases itself.
                return
            reservation.rejected = True
            try:
                message = build_tool_result_message(reservation.call, build_tool_execution_error_result(error),
                    is_error=True, timestamp_ms=self._runner._clock())
                self._record(message)
            finally:
                self._release_dispatch(reservation)

    def _dispatch_reserved(self, reservation: _DispatchReservation) -> Any:
        with self._guard:
            if reservation.rejected:
                # A queued work item from an unsuccessful submit cannot later
                # become an unowned write after the admission has settled.
                return None
            reservation.started = True
        call, receipt = reservation.call, reservation.receipt
        caught = None
        try:
            try:
                self._runner._assert_identity()

                def before_memory_producer() -> None:
                    self._runner._ensure_memory_intent(self.session, turn_id=self._publication_turn_id)
                    receipt["memoryProducerStarted"] = True

                receipt["sourceExecuted"] = call["name"] in self._sources
                with _observe_memory_write_entry(before_memory_producer if receipt["memoryMutationOwner"] else None):
                    result = self._dispatcher.dispatch(call["name"], call["arguments"], tool_call_id=call["id"])
                receipt["result"] = deepcopy(result)
                payload = _result_message_payload(result, model_json=self._model_prompt is not None)
                failed = result.get("isError") is True or result.get("status") == "error"
            except Exception as error:
                caught = error
                receipt["error"] = {"type": type(error).__name__, "message": str(error),
                                    "attributes": deepcopy(vars(error))}
                payload = build_tool_execution_error_result(error)
                failed = True
                result = None
            message = build_tool_result_message(call, payload, is_error=failed,
                timestamp_ms=self._runner._clock(), result_content_source=self._sources.get(call["name"]))
            with self._transcript_guard, self._guard:
                self._record(message)
            if caught is not None:
                raise caught
            return result
        finally:
            self._release_dispatch(reservation)

    def dispatch(self, tool_call_id: str, name: str, arguments: Mapping[str, Any]) -> Any:
        return self._dispatch_reserved(self._reserve(tool_call_id, name, arguments))

    async def dispatch_async(self, tool_call_id: str, name: str, arguments: Mapping[str, Any]) -> Any:
        reservation = self._reserve(tool_call_id, name, arguments)
        try:
            operation = asyncio.get_running_loop().run_in_executor(None, self._dispatch_reserved, reservation)
        except BaseException as error:
            self._reject_submission(reservation, error)
            raise
        try:
            return await asyncio.shield(operation)
        except asyncio.CancelledError:
            operation.add_done_callback(_consume)
            raise

    async def _close_and_join(self) -> None:
        loop = asyncio.get_running_loop()
        with self._guard:
            self._open = False
            if self._model_prompt is not None:
                self._model_prompt.close()
            if not self._active:
                return
            settled = loop.create_future()
            self._waiters.append((loop, settled))
        await asyncio.shield(settled)


def _resolve(future: asyncio.Future) -> None:
    if not future.done():
        future.set_result(None)


def _consume(future: asyncio.Future) -> None:
    if not future.cancelled():
        future.exception()


@dataclass(frozen=True)
class FlushModelRoute:
    """One host-owned provider and model candidate for a maintenance run."""

    provider: str
    model: str


@dataclass(frozen=True)
class FlushModelSelection(FlushModelRoute):
    """The requested route and fallback policy before candidates are attempted."""

    requested_route_resolution: str | None
    fallbacks_override: tuple[str, ...] | None


class FlushModelUnavailable(Exception):
    """The host exhausted this candidate's transport retries and permits a fallback."""


def _flush_model_route(reference: str, active_provider: str) -> FlushModelRoute:
    # The maintenance model follows the pinned first-slash rule. A partially
    # qualified reference remains the complete model name on the active provider.
    reference = js_trim(reference)
    provider, slash, model = reference.partition("/")
    if slash and js_trim(provider) and js_trim(model):
        return FlushModelRoute(js_trim(provider), js_trim(model))
    return FlushModelRoute(active_provider, reference)


@dataclass(frozen=True)
class FlushModelExecutor:
    """A route-aware ``execute_flush`` callback for both foreground and detached runners.

    Supply the conversation's resolved provider, model and configured fallback list.
    An explicit session-level fallback override takes precedence over that list. The
    host executes and retries each candidate's transport inside ``execute_candidate``.
    Raising ``FlushModelUnavailable`` lets an inherited route try the next candidate.
    """

    provider: str
    model: str
    fallbacks: Sequence[str]
    execute_candidate: Callable[
        [HostTurn, FlushModelRoute, FlushModelSelection], Awaitable[HostModelResult | None]
    ]
    requested_route_resolution: str | None = None
    fallbacks_override: tuple[str, ...] | None = None

    def __post_init__(self):
        if isinstance(self.fallbacks, str) or isinstance(self.fallbacks_override, str):
            raise TypeError("Flush fallbacks must be a sequence of model references")
        object.__setattr__(self, "fallbacks", tuple(self.fallbacks))
        if self.fallbacks_override is not None:
            object.__setattr__(self, "fallbacks_override", tuple(self.fallbacks_override))

    def selection_for(self, request: FlushRequest) -> FlushModelSelection:
        override = request.model
        if override and js_trim(override):
            route = _flush_model_route(override, self.provider)
            return FlushModelSelection(route.provider, route.model, "raw", ())
        return FlushModelSelection(
            self.provider, self.model, self.requested_route_resolution, self.fallbacks_override
        )

    async def __call__(self, turn: HostTurn) -> HostModelResult | None:
        if turn.flush_request is None:
            raise ValueError("A routed flush requires a maintenance turn")
        selection = self.selection_for(turn.flush_request)
        fallback_refs = self.fallbacks if selection.fallbacks_override is None else selection.fallbacks_override
        routes = [FlushModelRoute(selection.provider, selection.model)]
        for reference in fallback_refs:
            route = _flush_model_route(reference, self.provider)
            if route.model and route not in routes:
                routes.append(route)
        # Let the final unavailable exception reach ordinary flush completion and error recording.
        for route in routes[:-1]:
            try:
                return await self.execute_candidate(turn, route, selection)
            except FlushModelUnavailable:
                continue
        return await self.execute_candidate(turn, routes[-1], selection)


class HostSessionRunner:
    """One reusable host session with durable context and a publication barrier.

    Different runner instances for the same catalog/agent/key share a process
    lane. Active use across event loops fails closed; multiple processes and
    arbitrary filesystem writes outside the provided dispatcher are not fenced.
    """

    def __init__(self, kit: HostKit, catalog: MemorySessionCatalog, *, session: SessionState,
                 extra_tools: Sequence[TurnTool] = (),
                 interrupted_publication: InterruptedPublicationPolicy = "require-acknowledgment") -> None:
        self.interrupted_publication = _validate_interrupted_publication(interrupted_publication)
        if not isinstance(kit, HostKit) or not isinstance(catalog, MemorySessionCatalog):
            raise TypeError("A runner requires HostKit and MemorySessionCatalog")
        if not isinstance(session, SessionState) or not session.session_key or not session.session_id:
            raise ValueError("A runner requires an explicit nonempty SessionState identity")
        if is_incognito_session_key(session.session_key):
            raise ValueError("Incognito host lifecycle writes are unsupported; use the volatile catalog APIs directly")
        if catalog.agent_id != normalize_session_agent_id(kit.memory.config.agent_id):
            raise ValueError("HostKit and session catalog belong to different agents")
        ledger = kit.memory.store.artifact_provenance
        if (ledger is None or kit._artifact_provenance is None
                or ledger.path.resolve() != kit._artifact_provenance.path.resolve()):
            raise ValueError("Construct HostKit with artifact_provenance, or use HostSessionRunner.open")
        if kit.memory.workspace.session_catalog is not catalog:
            raise ValueError("HostKit must use this exact session catalog for indexing")
        self.kit, self.catalog, self.artifact_provenance = kit, catalog, ledger
        # Reuse the catalog's actual canonical-key owner; do not duplicate its
        # provider-owned identity normalization rules in a host adapter.
        key = catalog._session_key(session.session_key)
        if not key:
            raise ValueError("The canonical session key must be nonempty")
        if key.startswith("agent:") and resolve_session_agent_id(key) != catalog.agent_id:
            raise ValueError("The session key belongs to another catalog agent")
        if Path(kit.memory.config.workspace_dir).resolve() != kit.memory.workspace.root.resolve():
            raise ValueError("HostKit config and workspace must describe the same owner")
        self.session = replace(session, session_key=key)
        self.extra_tools = tuple(extra_tools)
        if any(not isinstance(tool, TurnTool) for tool in self.extra_tools):
            raise TypeError("Extra host tools must be trusted TurnTool registrations")
        if any(inspect.iscoroutinefunction(tool.execute) for tool in self.extra_tools):
            raise TypeError("This runner profile uses synchronous registered tools; the model callback may be async")
        names = [tool["name"] for tool in kit.tools()] + [tool.name for tool in self.extra_tools]
        if len(names) != len(set(names)):
            raise ValueError("A host tool name must select exactly one registration")
        self._lane_key = (str(catalog.path), catalog.agent_id, key)
        self.last_outcome: HostTurnOutcome | None = None
        self.last_model_prompt: ModelPrompt | None = None
        self._active_turn: HostTurn | None = None
        self._cancel_requested = asyncio.Event()
        self._blocking_guard = threading.Lock()
        self._blocking_count = 0
        self._blocking_waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Future]] = []
        self._intent_guard = threading.Lock()
        self._intent_turn_id: str | None = None

    @classmethod
    def open(cls, workspace_dir: str | Path, *, catalog: MemorySessionCatalog, session: SessionState,
             config: MemoryConfig | None = None, extra_tools: Sequence[TurnTool] = (),
             artifact_provenance: MemoryArtifactProvenanceStore | None = None,
             interrupted_publication: InterruptedPublicationPolicy = "require-acknowledgment",
             **kit_options) -> HostSessionRunner:
        """Create the ledger before the immutable kit; pass its normal provider options."""
        _validate_interrupted_publication(interrupted_publication)
        if is_incognito_session_key(session.session_key):
            raise ValueError("Incognito host lifecycle writes are unsupported; use the volatile catalog APIs directly")
        config = config or MemoryConfig(workspace_dir=Path(workspace_dir).resolve(), agent_id=catalog.agent_id)
        if normalize_session_agent_id(config.agent_id) != catalog.agent_id:
            raise ValueError("HostKit and session catalog belong to different agents")
        key = catalog._session_key(session.session_key)
        if key and key.startswith("agent:") and resolve_session_agent_id(key) != catalog.agent_id:
            raise ValueError("The session key belongs to another catalog agent")
        if Path(config.workspace_dir).resolve() != Path(workspace_dir).resolve():
            raise ValueError("HostKit config and workspace must describe the same owner")
        index = config.resolved_store_path().resolve()
        ledger = artifact_provenance or MemoryArtifactProvenanceStore(index.with_name(f"{index.stem}.provenance.sqlite"))
        kit = HostKit.open(workspace_dir, config=config, session_catalog=catalog,
                           artifact_provenance=ledger, **kit_options)
        return cls(kit, catalog, session=session, extra_tools=extra_tools, interrupted_publication=interrupted_publication)

    def _activity(self):
        return agent_activity(self.kit.memory.workspace.root, self.catalog.agent_id, self.session.session_key)

    async def _reserve_lane(self) -> Callable[[], None]:
        # Count queued turns too. Cancellation during acquisition must release the count.
        with ExitStack() as stack:
            stack.enter_context(self._activity())
            stack.callback(await _acquire_lane(self._lane_key))
            return stack.pop_all().close

    def _clock(self) -> int:
        return int(self.catalog.now_ms())

    def _refresh_index(self, allow_deferred: bool = False) -> bool:
        """Default hosts retain their full synchronous publication barrier."""
        self.kit.memory.store.reindex(self.kit.memory.workspace)
        return True

    def _publication_index_status(self, published: bool) -> Literal["ready", "pending"]:
        return "ready" if published else "pending"

    def _index_needs_repair(self, auxiliary: Mapping[str, Any]) -> bool:
        return auxiliary.get("needsIndex") is True

    def _decorate_index_metadata(self, auxiliary: dict[str, Any], *, needs_index: bool,
                                 scope: Literal["all", "memory", "transcript"]) -> None:
        auxiliary["needsIndex"] = needs_index

    async def _blocking(self, function: Callable[..., Any], *args) -> Any:
        """Keep physical source custody even if its awaiting task is cancelled."""
        with self._blocking_guard:
            self._blocking_count += 1

        def release() -> None:
            with self._blocking_guard:
                self._blocking_count -= 1
                if self._blocking_count == 0:
                    for loop, future in self._blocking_waiters:
                        loop.call_soon_threadsafe(_resolve, future)
                    self._blocking_waiters.clear()

        def run() -> Any:
            try:
                return function(*args)
            finally:
                release()

        try:
            operation = asyncio.get_running_loop().run_in_executor(None, run)
        except BaseException:
            release()
            raise
        try:
            return await asyncio.shield(operation)
        except asyncio.CancelledError:
            operation.add_done_callback(_consume)
            raise

    async def _join_blocking(self) -> None:
        loop = asyncio.get_running_loop()
        with self._blocking_guard:
            if self._blocking_count == 0:
                return
            settled = loop.create_future()
            self._blocking_waiters.append((loop, settled))
        await asyncio.shield(settled)

    async def _terminal_cancelled(self, capture: _RunCapture, turn_id: str) -> HostTurnOutcome:
        """A cancelled producer cannot release work it no longer awaits itself."""
        turn = self._active_turn
        if turn is not None:
            await turn._close_and_join()
            known_appends = {row["messageId"] for row in capture.appends}
            capture.appends.extend(deepcopy(row) for row in turn._appends if row["messageId"] not in known_appends)
            known_tools = {(row["turnId"], row["toolCallId"]) for row in capture.receipts}
            capture.receipts.extend(deepcopy(row) for row in turn._receipts
                if (row["turnId"], row["toolCallId"]) not in known_tools)
            if turn.flush_request is None:
                capture.messages = turn.messages
            elif capture.flush is None:
                capture.flush = turn.flush_request.complete(capture.state, cancelled=True)
                capture.state = capture.flush.session
        await self._join_blocking()
        failures = [HostTurnFailure("producer", "CancelledError", "The admitted producer was cancelled", capture.accepted)]
        if capture.accepted:
            try:
                self._persist(capture.state, needs_index=True, turn_id=turn_id,
                    pending_memory_publication=_pending_publication(capture.receipts, turn_id, self.kit))
            except Exception as error:
                failures.append(_failure("cancel-finalization", error, committed=True))
        return HostTurnOutcome(turn_id, capture.state, tuple(capture.messages), tuple(capture.appends),
            tuple(capture.receipts), capture.accepted, _memory_wrote(capture.receipts, capture.flush),
            "failed" if capture.accepted else "not-run", tuple(failures), capture.flush,
            cancelled=True, payloads=tuple(deepcopy(capture.payloads)),
            memory_publication=_memory_publication(capture.receipts, capture.flush,
                                                   inherited=capture.memory_publication))

    def _assert_identity(self) -> None:
        current = self.catalog.get_session_entry(self.session.session_key)
        if current is None or current.get("sessionId") != self.session.session_id:
            raise RuntimeError("The current session incarnation changed; reopen the runner")

    def _assert_maintenance_current(self) -> None:
        self._assert_identity()
        if self._cancel_requested.is_set():
            raise asyncio.CancelledError("Host maintenance was cancelled")

    def _assert_publication_owner(self, pending: Mapping[str, Any]) -> None:
        ledger = self.kit.memory.store.artifact_provenance
        if (pending["workspace"] != str(self.kit.memory.workspace.root.resolve())
                or pending["indexPath"] != str(self.kit.memory.store.path.resolve())
                or pending["provenancePath"] != str(self.artifact_provenance.path.resolve())
                or ledger is None or pending["provenancePath"] != str(ledger.path.resolve())):
            raise RuntimeError("The pending memory publication belongs to a different workspace, index or provenance store")

    def _session_messages(self, continuation, *, responses=False):
        records = _stored_interrupted_publications(continuation["instanceEntry"], include_acknowledged=True)
        if not records:
            return continuation["llmMessages"], continuation["context"]["messages"]
        for record in records:
            self._assert_publication_owner(record)
        return recovered_session_messages(continuation, {record["turnId"] for record in records},
            now_ms=self._clock(), responses=responses)

    def _ensure_memory_intent(self, state: SessionState, *, turn_id: str, runtime_admission=None) -> None:
        """Record custody before the first owned memory producer may mutate."""
        with self._intent_guard:
            ledger = self.kit.memory.store.artifact_provenance
            if ledger is None or ledger.path.resolve() != self.artifact_provenance.path.resolve():
                raise ValueError("The memory provenance store changed; reopen the runner")
            if self._intent_turn_id == turn_id:
                return
            self._assert_identity()
            self._persist(state, needs_index=True, turn_id=turn_id,
                pending_memory_publication=_publication_marker(turn_id, self.kit, stage="intent"),
                index_scope="memory", active_writer=True, runtime_admission=runtime_admission)
            self._intent_turn_id = turn_id

    def _load(self, *, create: bool = True) -> tuple[SessionState, dict[str, Any], bool]:
        current = self.catalog.get_session_entry(self.session.session_key)
        if current is None:
            if not create:
                raise RuntimeError("Restart recovery requires the original session")
            entry = deepcopy(dict(self.session.entry))
            entry["sessionId"] = self.session.session_id
            self.catalog.upsert_session(self.session.session_key, entry)
            current = self.catalog.get_session_entry(self.session.session_key)
        if current.get("sessionId") != self.session.session_id:
            raise RuntimeError("The current session incarnation changed; reopen the runner")
        if current.get("incognito") is True:
            raise ValueError("Incognito host lifecycle writes are unsupported")
        continuation = self.catalog.read_continuation(self.session.session_id, session_key=self.session.session_key)
        if continuation is None:
            raise RuntimeError("The registered conversation has no continuation snapshot")
        entry = continuation["instanceEntry"]
        auxiliary = entry.get(_STATE, {})
        if (not isinstance(auxiliary, Mapping) or type(auxiliary.get("version", 1)) is not int
                or auxiliary.get("version", 1) != 1):
            raise ValueError("The stored host lifecycle state is invalid")
        state = SessionState.from_json({"sessionKey": self.session.session_key, "sessionId": self.session.session_id,
            "entry": entry, "kind": auxiliary.get("kind", self.session.kind),
            "lastOutputTokens": auxiliary.get("lastOutputTokens", self.session.last_output_tokens),
            "seenTruncationSignatures": auxiliary.get("seenTruncationSignatures", list(self.session.seen_truncation_signatures)),
            "completedBootstrapTurn": auxiliary.get("completedBootstrapTurn", self.session.completed_bootstrap_turn)})
        return state, continuation, self._index_needs_repair(auxiliary)

    def _persist(self, state: SessionState, *, needs_index: bool, turn_id: str,
                 pending_memory_publication: object = _KEEP_PUBLICATION,
                 expected_pending_turn_id: str | None = None,
                 acknowledgment: Mapping[str, Any] | None = None,
                 active_writer: bool = False,
                 runtime_admission: Mapping[str, Any] | None = None,
                 index_scope: Literal["all", "memory", "transcript"] = "all") -> None:
        current = self.catalog.get_session_entry(state.session_key)
        if current is None or current.get("sessionId") != state.session_id:
            raise RuntimeError("The current session incarnation changed during this turn")
        continuation = self.catalog.read_continuation(state.session_id, session_key=state.session_key)
        if continuation is None:
            raise RuntimeError("The current transcript disappeared during this turn")
        previous = continuation["instanceEntry"]
        entry = deepcopy(previous)
        auxiliary = deepcopy(dict(entry.get(_STATE, {})))
        pending = _stored_pending_publication(entry)
        if pending is not None and pending["turnId"] != turn_id:
            raise RuntimeError("The pending memory publication belongs to another turn")
        history = _stored_interrupted_publications(entry, include_acknowledged=True)
        if any(item["turnId"] == turn_id for item in history):
            raise RuntimeError("The interrupted turn may not publish again")
        if runtime_admission is not None:
            if auxiliary != runtime_admission:
                raise RuntimeError("The host lifecycle state changed before runtime admission")
        elif active_writer or history or self.interrupted_publication == "openclaw":
            if auxiliary.get("lastTurnId") != turn_id:
                raise RuntimeError("A newer turn owns this session")
        if expected_pending_turn_id is not None:
            if pending is None or pending["turnId"] != expected_pending_turn_id:
                raise RuntimeError("The pending memory publication changed; acknowledge its current turn id")
            self._assert_publication_owner(pending)
        for key in _ENTRY_FIELDS:
            if key in state.entry:
                entry[key] = deepcopy(state.entry[key])
            else:
                entry.pop(key, None)
        auxiliary.update({"version": 1, "kind": state.kind, "lastOutputTokens": state.last_output_tokens,
            "seenTruncationSignatures": list(state.seen_truncation_signatures),
            "completedBootstrapTurn": state.completed_bootstrap_turn, "needsIndex": needs_index, "lastTurnId": turn_id})
        self._decorate_index_metadata(auxiliary, needs_index=needs_index, scope=index_scope)
        if pending_memory_publication is not _KEEP_PUBLICATION:
            if active_writer:
                auxiliary["activeMemoryPublicationProcess"] = _writer_process()
            else:
                auxiliary.pop("activeMemoryPublicationProcess", None)
            if pending_memory_publication is None:
                auxiliary.pop("pendingMemoryPublication", None)
            else:
                auxiliary["pendingMemoryPublication"] = deepcopy(pending_memory_publication)
        if acknowledgment is not None:
            auxiliary["lastMemoryPublicationAcknowledgment"] = deepcopy(dict(acknowledgment))
        entry[_STATE] = auxiliary
        entry["updatedAt"] = self._clock()
        self.catalog.upsert_session(state.session_key, entry, _expected_host_entry=previous)

    async def acknowledge_memory_publication(self, *, expected_turn_id: str) -> None:
        """Accept CURRENT files, reindex them and release the matching uncertainty.

        This is the host's explicit acknowledgment after inspecting the saved
        files. It does not establish which historical write survived, replay a
        tool, or assert that requested bytes still exist. Cancellation before
        acknowledgment commits, index failure, identity rotation and a changed
        pending turn keep the marker.
        The same in-process session lane used by run_turn owns this operation.
        """
        if not isinstance(expected_turn_id, str) or not expected_turn_id:
            raise ValueError("expected_turn_id must be a nonempty string")
        ancestors = tuple(owner for owner in _current_lanes.get() if owner.active)
        if any(owner.key == self._lane_key for owner in ancestors):
            raise RuntimeError("A model callback cannot acknowledge its own active session turn")
        release = await self._reserve_lane()
        admission = _Admission(self._lane_key)
        token = _current_lanes.set((*ancestors, admission))
        cancelled = asyncio.Event()

        async def acknowledge() -> None:
            self._assert_identity()
            state, continuation, _ = self._load()
            entry = continuation["instanceEntry"]
            active = _stored_pending_publication(entry)
            historical = next((record for record in _stored_interrupted_publications(entry)
                               if record["turnId"] == expected_turn_id), None)
            if historical is None:
                if active is None or active["turnId"] != expected_turn_id:
                    raise RuntimeError("No matching pending memory publication; inspect its current turn id")
                _assert_writer_stopped(entry[_STATE])
            pending = historical or active
            self._assert_publication_owner(pending)
            if cancelled.is_set():
                raise asyncio.CancelledError("The memory publication acknowledgment was cancelled")
            published = await self._blocking(self._refresh_index, False)
            if not published:
                raise RuntimeError("Memory publication acknowledgment requires an actual index publication")
            if cancelled.is_set():
                raise asyncio.CancelledError("The memory publication acknowledgment was cancelled")
            # Read the live metadata after IO, preserving independent edits.
            self._assert_identity()
            state, continuation, _ = self._load()
            entry = continuation["instanceEntry"]
            acknowledgment = {"turnId": expected_turn_id, "acknowledgedAt": self._clock(),
                              "workspace": pending["workspace"], "indexPath": pending["indexPath"],
                              "provenancePath": pending["provenancePath"]}
            if historical is None:
                if _stored_pending_publication(entry) != pending:
                    raise RuntimeError("The pending memory publication changed during acknowledgment")
                self._persist(state, needs_index=False, turn_id=expected_turn_id,
                    pending_memory_publication=None, expected_pending_turn_id=expected_turn_id,
                    acknowledgment=acknowledgment)
            else:
                if historical not in _stored_interrupted_publications(entry):
                    raise RuntimeError("The interrupted memory publication changed during acknowledgment")
                expected = entry[_STATE]
                updated = deepcopy(expected)
                for record in updated["interruptedMemoryPublications"]:
                    if record["turnId"] == expected_turn_id:
                        record["acknowledgedAt"] = acknowledgment["acknowledgedAt"]
                updated["lastMemoryPublicationAcknowledgment"] = acknowledgment
                # A current turn may have incurred its own search-index debt.
                self.catalog.upsert_session(state.session_key, {**entry, _STATE: updated},
                                            _expected_host_entry=entry)
            self.session = state

        producer = asyncio.create_task(acknowledge())
        cancellation = None
        try:
            while True:
                try:
                    await asyncio.shield(producer)
                    break
                except asyncio.CancelledError as error:
                    cancellation = error
                    cancelled.set()
                    if producer.done() and producer.cancelled():
                        break
            if cancellation is not None:
                raise cancellation
        finally:
            # shield keeps an accepted synchronous index source alive; never
            # release the lane while it can still publish into this workspace.
            joining = asyncio.create_task(self._join_blocking())
            while not joining.done():
                try:
                    await asyncio.shield(joining)
                except asyncio.CancelledError:
                    cancelled.set()
            joining.result()
            admission.active = False
            _current_lanes.reset(token)
            release()

    async def run_turn(self, user_message: str | Mapping[str, Any], *,
                       execute: Callable[[HostTurn], Awaitable[HostModelResult | None]],
                       execute_flush: Callable[[HostTurn], Awaitable[HostModelResult | None]] | None = None,
                       request_id: str | None = None, sender_is_owner: bool | None = True,
                       context_window_tokens: int | None = None,
                       prompt_context: RuntimePromptInput | None = None,
                       intent_audience: IntentAudience | None = None) -> HostTurnOutcome:
        """Run the real host callback and hold admission until its accepted work settles.

        Caller cancellation remains cancellation, but is delivered only after
        the producer and all accepted dispatches settle. Inspect ``last_outcome``
        for committed effects after cancellation. A replayed request id never
        silently starts another provider turn.
        """
        if not callable(execute) or execute_flush is not None and not callable(execute_flush):
            raise TypeError("Host execution callbacks must be callable")
        if request_id is not None and (not isinstance(request_id, str) or not request_id):
            raise ValueError("request_id must be a nonempty string")
        if prompt_context is not None and not isinstance(prompt_context, RuntimePromptInput):
            raise TypeError("prompt_context must be RuntimePromptInput or None")
        ancestors = tuple(owner for owner in _current_lanes.get() if owner.active)
        if any(owner.key == self._lane_key for owner in ancestors):
            raise RuntimeError("A model callback cannot reenter its own session turn")
        release = await self._reserve_lane()
        admission = _Admission(self._lane_key)
        token = _current_lanes.set((*ancestors, admission))
        cancellation = None
        turn_id = request_id or uuid4().hex
        try:
            self._cancel_requested = asyncio.Event()
            self._intent_turn_id = None
            capture = _RunCapture(self.session, [], [], [])
            producer = asyncio.create_task(self._produce(user_message, execute, execute_flush, turn_id,
                sender_is_owner, context_window_tokens, capture, prompt_context, intent_audience))
            while True:
                try:
                    outcome = await asyncio.shield(producer)
                    break
                except asyncio.CancelledError as error:
                    cancellation = error
                    self._cancel_requested.set()
                    if self._active_turn is not None:
                        self._active_turn.cancel_requested.set()
                    if producer.done() and producer.cancelled():
                        # A terminal cancelled Future never becomes awaitable
                        # success. Join its real sources under a new owner,
                        # rather than spinning on shield(done_cancelled).
                        settlement = asyncio.create_task(self._terminal_cancelled(capture, turn_id))
                        while True:
                            try:
                                outcome = await asyncio.shield(settlement)
                                break
                            except asyncio.CancelledError:
                                self._cancel_requested.set()
                                if settlement.done() and settlement.cancelled():
                                    settlement = asyncio.create_task(self._terminal_cancelled(capture, turn_id))
                        break
            if cancellation is not None:
                outcome = replace(outcome, cancelled=True)
            self.last_outcome = outcome
            self.session = outcome.session
            delivery = self._terminal_delivery(outcome)
            if isinstance(delivery, HostTurnOutcome):
                outcome = delivery
                self.last_outcome = outcome
            elif delivery is not None:
                delivering = asyncio.create_task(delivery)
                while True:
                    try:
                        outcome = await asyncio.shield(delivering)
                        break
                    except asyncio.CancelledError as error:
                        cancellation = error
                        self._cancel_requested.set()
                        if delivering.done() and delivering.cancelled():
                            outcome = self.last_outcome or outcome
                            break
                    except Exception as error:
                        if cancellation is not None:
                            outcome = replace(self.last_outcome or outcome, cancelled=True)
                            self.last_outcome = outcome
                            self.session = outcome.session
                            raise cancellation from error
                        raise
                if cancellation is not None:
                    outcome = replace(outcome, cancelled=True)
                self.last_outcome = outcome
                self.session = outcome.session
            if cancellation is not None:
                raise cancellation
            return outcome
        finally:
            self._active_turn = None
            admission.active = False
            _current_lanes.reset(token)
            release()

    async def _invoke_flush(self, execute_flush, maintenance: HostTurn):
        return await execute_flush(maintenance)

    def _terminal_delivery(self, outcome: HostTurnOutcome):
        """Optional host transport acknowledgment, still inside foreground custody."""
        return None

    async def _run_after_turn(self, state, **options):
        return await self._run_flush(state, **options)

    async def _run_flush(self, state, *, result, messages, continuation, trust,
                              turn_id, execute_flush, context_window_tokens, capture,
                              receipts, failures, usage_applied: bool = False, prompt_for_estimate="", runtime_admission=None):
        """Run the real maintenance path; managed background owners reuse this custody."""
        def assert_flush_current() -> None:
            self._assert_maintenance_current()
            self._ensure_memory_intent(state, turn_id=turn_id, runtime_admission=runtime_admission)

        try:
            options = dict(transcript=messages, context_window_tokens=context_window_tokens,
                transcript_events=continuation["visibleEvents"],
                untrusted_turn=lambda: trust.resolve_origin_class() == "untrusted",
                assert_current=assert_flush_current)
            record = (await self._blocking(lambda: self.kit.prepare_flush(state, prompt_for_estimate=prompt_for_estimate, **options)) if usage_applied else
                      self.kit.after_turn(state, usage=result.usage, **options))
        except (asyncio.CancelledError, Exception):
            # The visible model finished before optional maintenance was
            # interrupted. Retain its actual usage even though no flush
            # target or request may be created by this stale owner.
            state = state if usage_applied else apply_turn_usage(
                state, result.usage)
            capture.state = state
            raise
        state = record.session
        capture.state = state
        if record.flush_failure is not None:
            failures.append(HostTurnFailure("flush-prepare", "MemoryFlushFailure",
                                           format_error_message(record.flush_failure.error)))
        if record.flush is not None:
            capture.maintenance_phase = "flush"
            request = record.flush
            if execute_flush is None:
                failures.append(HostTurnFailure("flush", "MissingFlushExecutor", "A due memory flush needs execute_flush"))
                flush_outcome = request.complete(state, cancelled=True)
                capture.flush = flush_outcome
            else:
                maintenance = HostTurn(self, f"{turn_id}:flush", state, None, request.messages, trust,
                    flush=request, publication_turn_id=turn_id)
                self._active_turn = maintenance
                flush_error = None
                flush_result = HostModelResult()
                try:
                    flush_result = _model_result(await self._invoke_flush(execute_flush, maintenance))
                except asyncio.CancelledError as error:
                    flush_error = error
                    failures.append(_failure("flush", error))
                except Exception as error:
                    flush_error = error
                    failures.append(_failure("flush", error))
                finally:
                    await maintenance._close_and_join()
                    receipts.extend(deepcopy(maintenance._receipts))
                tool_errors = [row["result"] for row in maintenance._receipts
                    if isinstance(row.get("result"), Mapping) and (row["result"].get("isError") is True
                        or row["result"].get("status") == "error")]
                execution_errors = [row[field]["message"] for row in maintenance._receipts
                    for field in ("error", "schedulingError") if field in row]
                if flush_error is None and (tool_errors or execution_errors):
                    # Tool result envelopes are not final reply payloads. A
                    # failed actual maintenance write is an explicit host
                    # failure even if the model returns an ordinary reply.
                    text = [str(item.get("error") or item.get("text") or item) for item in tool_errors]
                    flush_error = RuntimeError("Memory flush tool failed: " + "; ".join([*text, *execution_errors]))
                authority_withdrawn = isinstance(flush_error, asyncio.CancelledError)
                if not authority_withdrawn:
                    try:
                        self._assert_maintenance_current()
                    except (asyncio.CancelledError, Exception) as error:
                        authority_withdrawn = True
                        failures.append(_failure("flush-authority", error,
                                                 committed=_memory_wrote(maintenance._receipts, None)))
                # Withdrawn authority must not stamp success. The genuine
                # cancelled completion still reports already appended bodies.
                flush_outcome = request.complete(state, error=flush_error, cancelled=authority_withdrawn,
                                                 payloads=(*flush_result.payloads, *tool_errors))
                state = flush_outcome.session
                capture.flush = flush_outcome
                capture.state = state
                if flush_outcome.failure is not None:
                    failures.append(HostTurnFailure("flush", "MemoryFlushFailure",
                                                   format_error_message(flush_outcome.failure.error),
                                                   flush_outcome.wrote))
        return state

    async def _settle_memory(self, state, turn_id, receipts, failures, *, index_scope="transcript"):
        """Persist actual effects and publication without fabricating a user admission."""
        for receipt in receipts:
            actual = receipt.get("result")
            if "schedulingError" in receipt:
                error = receipt["schedulingError"]
                failures.append(HostTurnFailure("tool-scheduling", error["type"], format_error_message(error["message"])))
            if "error" in receipt:
                error = receipt["error"]
                failures.append(HostTurnFailure("tool", error["type"], format_error_message(error["message"])))
            elif isinstance(actual, Mapping) and (actual.get("status") == "error" or actual.get("isError") is True):
                publication = _receipt_publication(receipt)
                failures.append(HostTurnFailure("tool", "ToolExecutionFailure",
                    format_error_message(actual.get("error") or actual.get("text") or actual),
                    _memory_wrote([receipt], None), publication))
        index_errors = [error for row in receipts if (error := _after_write_error(row))]
        for error in index_errors:
            failures.append(HostTurnFailure("tool-index", "IndexPublicationFailure", format_error_message(error), True))
        try:
            self._persist(state, needs_index=True, turn_id=turn_id,
                pending_memory_publication=_pending_publication(receipts, turn_id, self.kit),
                index_scope=index_scope)
            if index_errors:
                index_status = "failed"
            else:
                published = await self._blocking(self._refresh_index, True)
                self._persist(state, needs_index=not published, turn_id=turn_id)
                index_status = self._publication_index_status(published)
        except Exception as error:
            index_status = "failed"
            failures.append(_failure("publication", error, committed=True))
        return index_status

    def _prepare_model_prompt(self, effective_prompt, options, context, user_key, context_window_tokens=None):
        options = replace(options,
            host_timezone=options.host_timezone if options.host_timezone is not None else self.kit._timezone,
            host_time_format=options.host_time_format if options.host_time_format is not None else self.kit._time_format)
        snapshot = self.catalog.read_transcript(self.session.session_id)
        header = next((event for event in snapshot.events if event.get("type") == "session"), {}) if snapshot else {}
        version = header.get("version", 4)
        registry = [*context.tools, *(tool.definition for tool in self.extra_tools if tool.definition is not None)]
        prompt = ModelPrompt(effective_prompt, options, tools=registry,
            allow_memory_guidance=context.session.kind not in MINIMAL_PROMPT_KINDS,
            workspace_prompt="\n\n".join(filter(None, (context.workspace.prompt_text, context.project_memory))), citations_mode=self.kit.memory.config.citation_mode,
            identity=self.kit._identity, now_ms=self._clock(), session_version=version, user_key=user_key,
            session_key=self.session.session_key, session_id=self.session.session_id,
            context_window_tokens=context_window_tokens,
            history_events=select_visible_transcript_events(list(snapshot.events)) if snapshot else ())
        self.last_model_prompt = prompt
        return prompt

    def _append_control(self, events, control, now_ms, *, expected_version=None, checkpoints=()):
        appended = []
        timestamp = timestamp_ms_to_iso(now_ms)
        if not events:
            appended.append({"type": "session", "version": 4, "id": self.session.session_id,
                             "timestamp": timestamp, "cwd": str(self.kit.memory.workspace.root)})
        appended.extend(checkpoints)
        parent = checkpoints[-1]["id"] if checkpoints else resolve_message_append_parent(events or appended)
        appended.append({"type": "custom", "parentId": parent,
                         "timestamp": timestamp, **control})
        self.catalog.append_events(self.session.session_id, appended,
            updated_at_ms=now_ms, session_key=self.session.session_key, expected_version=expected_version,
            _host_compaction=bool(checkpoints))

    def _append_model_snapshot(self, prompt):
        """Append the history owner's genuine model-snapshot control, once."""
        owner = prompt.history_replay
        if owner is None or owner.snapshot_to_append is None:
            return
        snapshot = self.catalog.read_transcript(self.session.session_id)
        self._append_control(snapshot.events if snapshot else [],
            {"id": str(uuid4()), "customType": "model-snapshot", "data": deepcopy(owner.snapshot_to_append)},
            prompt.now_ms)
        owner.snapshot_to_append = None

    async def _produce(self, user_message, execute, execute_flush, turn_id, sender_is_owner,
                       context_window_tokens, capture: _RunCapture,
                       prompt_context: RuntimePromptInput | None = None,
                       intent_audience: IntentAudience | None = None) -> HostTurnOutcome:
        state = self.session
        failures: list[HostTurnFailure] = []
        appends = capture.appends
        receipts = capture.receipts
        messages = capture.messages
        accepted = False
        flush_outcome = None
        index_status = "not-run"
        result = HostModelResult()
        turn = None
        phase = "admission"
        trust = TurnTrust(turn_id, sender_is_owner=sender_is_owner)
        try:
            provenance = user_message.get("provenance") if isinstance(user_message, Mapping) else None
            restarting = isinstance(provenance, Mapping) and provenance.get("kind") == "internal_system" and (
                provenance.get("sourceTool") in ("restart", "main_session_restart_recovery"))
            state, continuation, needs_index = self._load(create=not restarting)
            capture.state = state
            entry = continuation["instanceEntry"]
            auxiliary = entry.get(_STATE, {})
            pending = _stored_pending_publication(entry)
            history = _stored_interrupted_publications(entry, include_acknowledged=True)
            unresolved = [record for record in history if "acknowledgedAt" not in record]
            interrupted = pending or (unresolved[0] if unresolved else None)
            if interrupted is not None:
                capture.memory_publication = "uncertain"
                phase = "publication-reconciliation"
                if self.interrupted_publication == "require-acknowledgment":
                    failures.append(HostTurnFailure(phase, "MemoryPublicationUncertain",
                        format_error_message(
                            f"Acknowledge current memory files for pending turn {interrupted['turnId']} before admitting another message"),
                        publication="uncertain"))
                    return HostTurnOutcome(turn_id, state, (), (), (), False, False, "not-run",
                        tuple(failures), memory_publication="uncertain")
            interrupted_ids = {record["turnId"] for record in history}
            for record in history:
                self._assert_publication_owner(record)
            if pending:
                self._assert_publication_owner(pending)
                _assert_writer_stopped(auxiliary)
                interrupted_ids.add(pending["turnId"])
            if interrupted_ids and _retries_interrupted_request(continuation, interrupted_ids, turn_id, user_message):
                raise RuntimeError("This interrupted request was already admitted; no model turn was repeated")
            guarded_admission = bool(interrupted_ids) or self.interrupted_publication == "openclaw"
            if needs_index:
                phase = "index-repair"
                published = await self._blocking(self._refresh_index, True)
                if not guarded_admission:
                    self._persist(state, needs_index=not published, turn_id=turn_id)
                    auxiliary = self.catalog.get_session_entry(state.session_key)[_STATE]
            phase = "before-turn"
            dated_daily_notes = self.interrupted_publication == "openclaw"
            if isinstance(user_message, Mapping) and user_message.get("provenance"):
                intent_audience = None
            if self.kit._active_project_keys:
                def prepare_context():
                    return self.kit.before_turn(state, dated_daily_notes=dated_daily_notes,
                                                allow_project_recall=sender_is_owner is True, intent_audience=intent_audience)

                context = await self._blocking(prepare_context)
                current = self.catalog.get_session_entry(state.session_key)
                if not current or current.get("sessionId") != state.session_id or current.get("incognito") is True:
                    raise RuntimeError("The session changed during prompt preparation")
            else:
                context = self.kit.before_turn(state, dated_daily_notes=dated_daily_notes, intent_audience=intent_audience)
            state = context.session
            capture.state = state
            user = {"role": "user", "content": user_message} if isinstance(user_message, str) else deepcopy(dict(user_message))
            if user.get("role") != "user" or "__openclaw" in user:
                raise ValueError("The host admission requires an ordinary user message")
            user.setdefault("timestamp", self._clock())
            user.setdefault("idempotencyKey", turn_id)
            prompt_owner = None
            queued_append = {}
            queued_history = None
            if prompt_context is not None:
                if not isinstance(user.get("content"), str):
                    raise TypeError("RuntimePromptInput requires the current prompt as string text")
                prompt_owner = self._prepare_model_prompt(user["content"], prompt_context, context, turn_id, context_window_tokens)
                if prompt_owner.prompt_submission.get("runtimeOnly"):
                    # A runtime-only event has no persisted source user whose
                    # idempotency identity could be carried to the model.
                    user.pop("idempotencyKey", None)
                if prompt_context.history_replay is not None and not prompt_context.suppress_next_user_message_persistence:
                    last_turn = continuation["instanceEntry"].get(_STATE, {}).get("lastTurnId")
                    queued = trailing_user(continuation["visibleEvents"], last_turn)
                    if queued and not prompt_owner.skip_submission and not prompt_owner.prompt_submission.get("runtimeOnly"):
                        queued_append["expected_mutation_at"] = continuation["version"]["updatedAt"]
                        queued_history = continuation["visibleEvents"]
                        previous = queued[0]["message"]
                        origin = user.get("provenance")
                        if not _restart_resumes_child_result(
                            origin, previous.get("provenance")):
                            prompt_owner.session_prompt = merge_queued_user_text(prompt_owner.session_prompt, previous)
                            prompt_owner.model_prompt = merge_queued_user_text(prompt_owner.model_prompt, previous)
                            if not (isinstance(origin, Mapping) and origin.get("kind") == "internal_system" and
                                    str(origin.get("sourceTool", "")).lower() == "main_session_restart_recovery"):
                                queued_append["detach_queued_user"] = queued[0]["id"]
                                queued_history = queued_history[:-(1 + len(queued[1]))]
                user = {**user, "content": prompt_owner.session_prompt}
            skip = prompt_owner is not None and prompt_owner.skip_submission
            suppress = prompt_context is not None and prompt_context.suppress_next_user_message_persistence
            runtime_only = prompt_owner is not None and prompt_owner.prompt_submission.get("runtimeOnly")
            if pending and (skip or suppress or runtime_only):
                raise RuntimeError("Recovering an interrupted publication requires a new persisted user message")
            if pending and self._cancel_requested.is_set():
                raise asyncio.CancelledError("Interrupted publication recovery was cancelled")
            if suppress and not skip:
                # Stage recovery on the same snapshot as the payload-free admission.
                queued_history = continuation["visibleEvents"]
                # Earlier suppressed turns may only have an assistant record.
                admitted_ids = (js_trim(f"{turn_id}:user"), js_trim(f"{turn_id}:message:0"))
                if any(isinstance(event, Mapping) and isinstance(event.get("id"), str)
                       and js_trim(event["id"]) in admitted_ids
                       for event in continuation["events"]):
                    raise RuntimeError("This request was already admitted; no model turn was repeated")
            from memory_remains.host.provider_overflow import ProviderTurnExecutor
            if isinstance(execute, ProviderTurnExecutor) and not (prompt_owner is not None and prompt_owner.skip_submission):
                if prompt_owner is None:
                    prompt_owner = self._prepare_model_prompt(user["content"], RuntimePromptInput(), context, turn_id)
                async def checkpoint_before_compaction(snapshot):
                    nonlocal state, auxiliary, flush_outcome
                    self._assert_maintenance_current()
                    # A required checkpoint runs under the foreground owner, even
                    # when the host schedules ordinary post-turn work in the background.
                    try:
                        state = await self._run_flush(state, result=None, messages=snapshot["context"]["messages"],
                            continuation=snapshot, trust=trust, turn_id=turn_id, execute_flush=execute_flush,
                            context_window_tokens=execute.context_window_tokens, capture=capture,
                            receipts=receipts, failures=failures, usage_applied=True,
                            prompt_for_estimate=user["content"], runtime_admission=auxiliary)
                    finally:
                        state = capture.state
                        flush_outcome = capture.flush
                        if self._intent_turn_id == turn_id:
                            # Commit the private write and its cycle independently of the pending user.
                            self._persist(state, needs_index=True, turn_id=turn_id,
                                pending_memory_publication=_pending_publication(receipts, turn_id, self.kit),
                                index_scope="memory", expected_pending_turn_id=turn_id)
                            current = self.catalog.get_session_entry(state.session_key)
                            auxiliary = current[_STATE]
                            self._intent_turn_id = None
                    self._assert_maintenance_current()
                    if flush_outcome and flush_outcome.cancelled:
                        raise asyncio.CancelledError("Pre-compaction checkpoint was cancelled")
                    if _memory_publication(receipts, flush_outcome) == "uncertain":
                        raise RuntimeError("Reconcile the checkpoint write before compacting")
                    return state

                preflight, checkpoints = await execute.prepare_admission(
                    self, state, turn_id, user["content"], prompt_owner.system_prompt, queued_history=queued_history,
                    offered_tools=prompt_owner.tools,
                    # An interrupted write retains custody until the new user is admitted atomically.
                    before_compaction=checkpoint_before_compaction if execute_flush is not None and not interrupted else None,
                )
                if preflight.skip_prompt_submission:
                    prior = self.catalog.read_continuation(state.session_id, session_key=state.session_key)
                    execute._emit("terminal", {"kind":"precheck","text":None})
                    failures.append(_failure("precheck", preflight.prompt_error or RuntimeError("Preflight skipped the provider request")))
                    # The private checkpoint can commit before foreground admission fails.
                    return HostTurnOutcome(turn_id, state, tuple(prior["llmMessages"]), (), tuple(receipts),
                        False, _memory_wrote(receipts, flush_outcome), "not-run", tuple(failures), flush_outcome,
                        memory_publication=_memory_publication(receipts, flush_outcome,
                                                               inherited=capture.memory_publication))
                if checkpoints:
                    if self._cancel_requested.is_set():
                        raise RuntimeError("The provider turn was cancelled before publishing recovery")
                    queued_append["admission_compactions"] = checkpoints
            if suppress and not skip:
                # Reserve the ordinary request ID without storing the prompt.
                # The version check rejects another writer racing the replay check.
                self._append_control(continuation["events"],
                    {"id": f"{turn_id}:user", "customType": "host-turn-admission"},
                    self._clock(), expected_version=continuation["version"],
                    checkpoints=queued_append.get("admission_compactions", ()))
                if guarded_admission and queued_append.get("admission_compactions"):
                    # The catalog clears this field as part of the compaction commit.
                    # Keep the original snapshot for all other admission checks.
                    auxiliary = dict(auxiliary)
                    auxiliary.pop("lastOutputTokens", None)
            elif not skip:
                if guarded_admission:
                    if self._cancel_requested.is_set():
                        raise asyncio.CancelledError("Interrupted publication recovery was cancelled")
                    updated = {**auxiliary, "lastTurnId": turn_id}
                    if pending:
                        updated.pop("pendingMemoryPublication")
                        updated.pop("activeMemoryPublicationProcess", None)
                        updated["interruptedMemoryPublications"] = [*history, pending]
                    queued_append["_host_admission"] = (auxiliary, updated)
                saved = self.catalog.append_message(state.session_id, user, session_key=state.session_key,
                    event_id=f"{turn_id}:user", now_ms=self._clock(), cwd=str(self.kit.memory.workspace.root),
                    **queued_append)
                appends.append(saved)
                if not saved["appended"]:
                    raise RuntimeError("This request was already admitted; no model turn was repeated")
            if isinstance(execute, ProviderTurnExecutor):
                for checkpoint in queued_append.get("admission_compactions", ()):
                    execute._emit("compacted", {"firstKeptEntryId": checkpoint["firstKeptEntryId"],
                                                "summary": checkpoint["summary"]})
                current = self.catalog.get_session_entry(state.session_key)
                if current is None or current.get("sessionId") != state.session_id:
                    raise RuntimeError("The current session changed during provider admission")
                state = _adopt_provider_compaction(state, current)
                capture.state = state
            accepted = True
            capture.accepted = True
            capture.memory_publication = "none"
            self._persist(state, needs_index=True, turn_id=turn_id, index_scope="transcript",
                          runtime_admission=auxiliary if guarded_admission and (skip or suppress) else None)
            continuation = self.catalog.read_continuation(state.session_id, session_key=state.session_key)
            replay = prompt_owner.history_replay if prompt_owner else None
            responses = (replay.is_responses if replay is not None else
                         isinstance(execute, ProviderTurnExecutor) and execute.model.api in OPENAI_RESPONSES_APIS)
            model_messages, projection_messages = self._session_messages(continuation, responses=responses)
            if suppress and not skip:
                model_messages = [*model_messages, deepcopy(user)]
                projection_messages = [*projection_messages, deepcopy(user)]
            if intent_audience is not None and not skip and not suppress:
                content = user.get("content")
                prefix = self.kit.matching_reminders(state, _collect_raw_session_text(content), intent_audience)
                if prefix:
                    context = replace(context, prepend_context=prefix)
                    if isinstance(content, str):
                        if prompt_owner is None:
                            prompt_owner = self._prepare_model_prompt(content, RuntimePromptInput(),
                                context, turn_id, context_window_tokens)
                        prompt_owner.model_prompt = prefix + "\n\n" + prompt_owner.model_prompt
                    else:
                        # Prepend to the model projection only, retaining the admitted media blocks.
                        current = projection_messages[-1]
                        blocks = [{"type": "text", "text": prefix + "\n\n"}, *current["content"]]
                        projection_messages = [*projection_messages[:-1], {**current, "content": blocks}]
            if prompt_owner is not None and not skip:
                prompt_owner.bind_current_user(projection_messages[-1], len(projection_messages) - 1,
                    prior_messages=projection_messages[:-1])
                self._append_model_snapshot(prompt_owner)
            elif prompt_owner is not None and prompt_owner.history_replay is not None:
                prompt_owner.history_replay.prepare(projection_messages)
                self._append_model_snapshot(prompt_owner)
            turn = HostTurn(self, turn_id, state, context, model_messages, trust,
                projection_messages=projection_messages, model_prompt=prompt_owner,
                context_window_tokens=context_window_tokens, responses=responses, dated_daily_notes=dated_daily_notes,
                intent_audience=intent_audience)
            self._active_turn = turn
            phase = "model"
            try:
                result = _model_result(None if skip else await execute(turn))
                capture.payloads = result.payloads
            finally:
                await turn._close_and_join()
                appends.extend(turn._appends)
                receipts.extend(deepcopy(turn._receipts))
                state = turn.session
                capture.state = state
                messages = turn.messages
                capture.messages = messages
            phase = "after-turn"
            continuation = self.catalog.read_continuation(state.session_id, session_key=state.session_key)
            if _memory_publication(receipts, None) == "uncertain":
                state = apply_turn_usage(
                    state, result.usage)
                capture.state = state
                # Optional maintenance must not add writes to an unresolved
                # publication. Settlement below records the real receipt first.
                phase = "publication-reconciliation"
                raise RuntimeError("A memory publication is uncertain; acknowledge current files before continuing")

            try:
                state = await self._run_after_turn(state, result=result, messages=messages,
                    continuation=continuation, trust=trust, turn_id=turn_id,
                    execute_flush=execute_flush, context_window_tokens=context_window_tokens,
                    capture=capture, receipts=receipts, failures=failures)
                flush_outcome = capture.flush
            finally:
                state = capture.state
                flush_outcome = capture.flush
                phase = capture.maintenance_phase or phase
            phase = "publication"
        except asyncio.CancelledError as error:
            failures.append(_failure(phase, error, committed=accepted))
        except Exception as error:
            if phase == "publication-reconciliation" and _memory_publication(receipts, None) == "uncertain":
                failures.append(HostTurnFailure(phase, type(error).__name__, format_error_message(error),
                    _memory_wrote(receipts, None), "uncertain"))
            else:
                failures.append(_failure(phase, error, committed=accepted))
        finally:
            if turn is not None:
                await turn._close_and_join()
            if accepted:
                index_status = await self._settle_memory(state, turn_id, receipts, failures)
            elif any(failure.phase == "index-repair" for failure in failures):
                index_status = "failed"
        return HostTurnOutcome(turn_id, state, tuple(messages), tuple(deepcopy(appends)), tuple(receipts),
            accepted, _memory_wrote(receipts, flush_outcome), index_status, tuple(failures), flush_outcome,
            payloads=tuple(deepcopy(result.payloads)),
            memory_publication=_memory_publication(receipts, flush_outcome,
                                                   inherited=capture.memory_publication))


def _adopt_provider_compaction(state, entry):
    count = entry.get("compactionCount") or 0
    if count <= (state.entry.get("compactionCount") or 0):
        return state
    updated = state.after_compaction()
    return replace(updated, entry={**updated.entry, "compactionCount": count})


def _restart_resumes_child_result(incoming: object, previous: object) -> bool:
    """A v2026.12.4 system restart replays a committed child result from its original entry."""
    if not isinstance(incoming, Mapping) or not isinstance(previous, Mapping):
        return False
    tool = previous.get("sourceTool")
    return (
        incoming.get("kind") == "internal_system" and incoming.get("sourceTool") == "restart"
        and previous.get("kind") == "inter_session" and isinstance(tool, str)
        and js_trim(tool) == "subagent_settle"
    )


def _memory_wrote(receipts, flush_outcome: FlushOutcome | None) -> bool:
    return bool(any(_receipt_publication(row) == "committed" or isinstance(row.get("result"), Mapping) and (
                    row.get("memoryPublicationOwner") is True and row["result"].get("status") == "ok"
                    and row["result"].get("action") not in {"unchanged", "skipped"}
                    or row.get("maintenance") is True and row["name"] == "write"
                    and row["result"].get("action") == "appended"
                    and (row["result"].get("status") == "ok" or bool(row["result"].get("afterWriteError"))))
                    for row in receipts)
                or flush_outcome is not None and flush_outcome.wrote)


def _receipt_publication(receipt) -> Literal["committed", "uncertain"] | None:
    if receipt.get("memoryPublicationOwner") is not True:
        return None
    result = receipt.get("result")
    value = result.get("publication") if isinstance(result, Mapping) else None
    return value if isinstance(value, str) and value in {"committed", "uncertain"} else None


def _after_write_error(receipt):
    if (receipt.get("memoryPublicationOwner") is not True
            and not (receipt.get("maintenance") is True and receipt.get("name") == "write")):
        return None
    result = receipt.get("result")
    return result.get("afterWriteError") if isinstance(result, Mapping) else None


def _memory_publication(receipts, flush_outcome, *, inherited="none") -> Literal["none", "committed", "uncertain"]:
    if (inherited == "uncertain" or any(_receipt_publication(row) == "uncertain" for row in receipts)
            or _unresolved_memory_intent(receipts)):
        return "uncertain"
    return "committed" if _memory_wrote(receipts, flush_outcome) else "none"


def _pending_publication(receipts, turn_id, kit):
    if any(_receipt_publication(row) == "uncertain" for row in receipts):
        return _publication_marker(turn_id, kit, stage="uncertain")
    return _publication_marker(turn_id, kit, stage="intent") if _unresolved_memory_intent(receipts) else None


def _publication_marker(turn_id, kit, *, stage):
    return {"turnId": turn_id, "publication": "uncertain", "stage": stage,
            "workspace": str(kit.memory.workspace.root.resolve()),
            "indexPath": str(kit.memory.store.path.resolve()),
            "provenancePath": str(kit.memory.store.artifact_provenance.path.resolve())}


def _unresolved_memory_intent(receipts) -> bool:
    for receipt in receipts:
        if receipt.get("memoryMutationOwner") is not True or receipt.get("memoryProducerStarted") is not True:
            continue
        if "result" not in receipt and "error" not in receipt:
            if receipt.get("sourceSettled") is True:
                return True
            # An in-flight producer is protected by this turn's durable intent;
            # its own admission must not be blocked by that pending work.
            continue
        result = receipt.get("result")
        if not isinstance(result, Mapping):
            return True
        if _receipt_publication(receipt) == "committed":
            continue
        if result.get("status") == "ok" and not result.get("isError"):
            continue
        if receipt.get("checkedMemoryPublicationOwner") is True and _receipt_publication(receipt) is None:
            # This exact checked replacement owner raises a typed publication
            # error after dispatch. Its ordinary refusal has no publication.
            continue
        return True
    return False


def _stored_pending_publication(entry):
    auxiliary = entry.get(_STATE, {})
    pending = auxiliary.get("pendingMemoryPublication")
    if pending is None:
        if "activeMemoryPublicationProcess" in auxiliary:
            raise ValueError("The stored memory publication writer has no pending intent")
        return None
    return _validate_publication_marker(pending)


def _validate_publication_marker(pending):
    fields = {"turnId", "publication", "workspace", "indexPath", "provenancePath"}
    if (not isinstance(pending, Mapping) or set(pending) not in (fields, fields | {"stage"})
            or not isinstance(pending["turnId"], str) or not pending["turnId"]
            or any(not isinstance(pending[name], str) or not Path(pending[name]).is_absolute()
                   for name in ("workspace", "indexPath", "provenancePath"))
            or pending["publication"] != "uncertain" or pending.get("stage", "uncertain") not in {"intent", "uncertain"}):
        raise ValueError("The stored memory publication uncertainty is invalid")
    return pending


def _stored_interrupted_publications(entry, *, include_acknowledged=False):
    auxiliary = entry.get(_STATE, {})
    history = auxiliary.get("interruptedMemoryPublications", [])
    if not isinstance(history, list):
        raise ValueError("The stored interrupted memory publications are invalid")
    active = _stored_pending_publication(entry)
    known = {active["turnId"]} if active else set()
    records = []
    for item in history:
        if not isinstance(item, Mapping):
            raise ValueError("The stored interrupted memory publication is invalid")
        marker = dict(item)
        acknowledged = marker.pop("acknowledgedAt", None)
        _validate_publication_marker(marker)
        if marker["turnId"] in known or ("acknowledgedAt" in item and type(acknowledged) is not int):
            raise ValueError("The stored interrupted memory publication is invalid")
        known.add(marker["turnId"])
        if acknowledged is None or include_acknowledged:
            records.append(item)
    return records


def _retries_interrupted_request(continuation, interrupted_ids, turn_id, user_message):
    if turn_id in interrupted_ids:
        return True
    key = message_idempotency_key(user_message) or js_trim(turn_id)
    if key in interrupted_ids:
        return True
    # A host may have supplied an idempotency key different from request_id.
    user_ids = {f"{prior}:user" for prior in interrupted_ids}
    return any(isinstance(event, Mapping) and event.get("id") in user_ids
               and message_idempotency_key(event.get("message")) == key
               for event in continuation["events"])
