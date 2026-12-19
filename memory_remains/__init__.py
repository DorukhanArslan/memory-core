"""memory-remains: memory for LLM agents, an unofficial Python port of OpenClaw memory-core.

The package root holds what a host needs to run memory for its agent: the host kit
(:mod:`memory_remains.host`), the core handle and its configuration, the embedding provider
interface with its OpenAI-compatible implementation, the workspace layouts and the errors a
host handles. Every other helper is imported from its submodule (CHANGELOG.md lists where
each name moved in 0.2.0).
"""

from memory_remains.bootstrap import (
    OPENCLAW_COMPAT_LAYOUT,
    MEMORY_REMAINS_WORKSPACE_LAYOUT,
    MEMORY_CORE_WORKSPACE_LAYOUT,
    WorkspaceLayout,
    WorkspaceStateMigrationRequiredError,
)
from memory_remains.client import Memory
from memory_remains.config import MemoryConfig
from memory_remains.curation import CurationError
from memory_remains.embeddings import EmbeddingProvider, OpenAICompatibleEmbeddingProvider
from memory_remains.flags import FeatureFlags
from memory_remains.host import (
    FlushOutcome,
    FlushRequest,
    HeartbeatOutcome,
    HeartbeatRun,
    HeartbeatScheduler,
    HostKit,
    HostModelResult,
    HostSessionRunner,
    HostTurn,
    HostTurnFailure,
    HostTurnOutcome,
    NewSession,
    ResetTurn,
    SessionState,
    ToolCallRepair,
    TurnContext,
    TurnRecord,
    TurnState,
    TurnUsage,
    RuntimePromptInput,
    HistoryReplayContext,
)
from memory_remains.tools.common import MemoryToolError, MemoryToolInputError
from memory_remains.workspace import UnsafeMemoryPathError

__version__ = "0.2.0"

__all__ = [
    "__version__",
    # The host kit: one HostKit per workspace, one SessionState per session, and the
    # handles its entry points return.
    "HostKit",
    "HostModelResult",
    "HostSessionRunner",
    "HostTurn",
    "HostTurnFailure",
    "HostTurnOutcome",
    "SessionState",
    "TurnUsage",
    "RuntimePromptInput",
    "HistoryReplayContext",
    "TurnContext",
    "TurnState",
    "TurnRecord",
    "FlushRequest",
    "FlushOutcome",
    "NewSession",
    "ResetTurn",
    "HeartbeatRun",
    "HeartbeatScheduler",
    "HeartbeatOutcome",
    "ToolCallRepair",
    # The core handle a kit is built on, and its configuration.
    "Memory",
    "MemoryConfig",
    "FeatureFlags",
    # Hybrid search needs an embedder.
    "EmbeddingProvider",
    "OpenAICompatibleEmbeddingProvider",
    # Which workspace files exist and are injected.
    "WorkspaceLayout",
    "MEMORY_REMAINS_WORKSPACE_LAYOUT",
    "MEMORY_CORE_WORKSPACE_LAYOUT",
    "OPENCLAW_COMPAT_LAYOUT",
    # Errors that reach a host.
    "MemoryToolInputError",
    "MemoryToolError",
    "CurationError",
    "UnsafeMemoryPathError",
    "WorkspaceStateMigrationRequiredError",
]
