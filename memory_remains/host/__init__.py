"""The memory-remains host kit: memory behaviour for one workspace as a few entry points.

HostSessionRunner owns session admission, durable records and index publication around
the application's model callback. HostKit composes the workspace memory primitives and
returns SessionState values for hosts that manage their own lifecycle. See docs/host_kit.md for the host integration guide.
"""

from memory_remains.host.flush import FlushOutcome, FlushRequest
from memory_remains.host.heartbeat_run import HeartbeatDispatch, HeartbeatOutcome, HeartbeatRun, ScheduledHeartbeatWake
from memory_remains.host.heartbeat_scheduler import HeartbeatScheduler
from memory_remains.host.kit import (
    DEFAULT_CONTEXT_WINDOW_TOKENS,
    MINIMAL_PROMPT_KINDS,
    HostKit,
    NewSession,
    ResetTurn,
    TurnContext,
    TurnRecord,
)
from memory_remains.host.lifecycle import (
    HostModelResult,
    HostSessionRunner,
    FlushModelExecutor,
    FlushModelRoute,
    FlushModelSelection,
    FlushModelUnavailable,
    HostTurn,
    HostTurnFailure,
    HostTurnOutcome,
)
from memory_remains.host.provider_overflow import ProviderSummaryRequest, ProviderTurnExecutor
from memory_remains.host.session import SessionState, TurnUsage
from memory_remains.host.tool_calls import ToolCallRepair
from memory_remains.host.turn import TurnState
from memory_remains.model_prompt import RuntimePromptInput
from memory_remains.history_replay import HistoryReplayContext

__all__ = [
    "DEFAULT_CONTEXT_WINDOW_TOKENS",
    "MINIMAL_PROMPT_KINDS",
    "FlushModelExecutor",
    "FlushModelRoute",
    "FlushModelSelection",
    "FlushModelUnavailable",
    "FlushOutcome",
    "FlushRequest",
    "HeartbeatDispatch",
    "HeartbeatOutcome",
    "HeartbeatRun",
    "HeartbeatScheduler",
    "HostKit",
    "HostModelResult",
    "ProviderSummaryRequest",
    "ProviderTurnExecutor",
    "HostSessionRunner",
    "HostTurn",
    "HostTurnFailure",
    "HostTurnOutcome",
    "NewSession",
    "ResetTurn",
    "SessionState",
    "ScheduledHeartbeatWake",
    "ToolCallRepair",
    "TurnContext",
    "TurnRecord",
    "TurnState",
    "TurnUsage",
    "RuntimePromptInput",
    "HistoryReplayContext",
]
