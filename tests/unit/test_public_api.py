import importlib
import json
import subprocess
import sys
from pathlib import Path

import memory_remains
from memory_remains import host
from memory_remains.curation import CurationConflictError, CurationUnavailableError

ROOT_HOST_CLASSES = {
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
}

ROOT_API = ROOT_HOST_CLASSES | {
    "__version__",
    "Memory",
    "MemoryConfig",
    "FeatureFlags",
    "EmbeddingProvider",
    "OpenAICompatibleEmbeddingProvider",
    "WorkspaceLayout",
    "MEMORY_REMAINS_WORKSPACE_LAYOUT",
    "MEMORY_CORE_WORKSPACE_LAYOUT",
    "OPENCLAW_COMPAT_LAYOUT",
    "MemoryToolInputError",
    "MemoryToolError",
    "CurationError",
    "UnsafeMemoryPathError",
    "WorkspaceStateMigrationRequiredError",
}


def test_root_exports_exactly_the_host_surface():
    assert len(memory_remains.__all__) == len(set(memory_remains.__all__))
    assert set(memory_remains.__all__) == ROOT_API
    for name in memory_remains.__all__:
        assert hasattr(memory_remains, name), name


def test_host_kit_classes_have_their_expected_import_paths():
    host_only = {
        "FlushModelExecutor", "FlushModelRoute", "FlushModelSelection", "FlushModelUnavailable",
        "HeartbeatDispatch", "ScheduledHeartbeatWake", "ProviderSummaryRequest", "ProviderTurnExecutor",
    }
    kit_classes = {name for name in host.__all__ if isinstance(getattr(host, name), type)}

    assert kit_classes == ROOT_HOST_CLASSES | host_only
    for name in ROOT_HOST_CLASSES:
        assert getattr(memory_remains, name) is getattr(host, name)
    for name in host_only:
        assert not hasattr(memory_remains, name)


def test_public_import_paths_are_available():
    repo = Path(memory_remains.__file__).resolve().parents[1]
    moved = json.loads((repo / "tests/fixtures/public_imports.json").read_text())

    assert sum(len(names) for names in moved.values()) == 152
    for module_name, names in moved.items():
        module = importlib.import_module(module_name)
        for name in names:
            assert hasattr(module, name), f"{module_name}.{name}"
            assert name in getattr(module, "__all__", names), f"{module_name}.{name}"


def test_memory_keeps_only_the_core_handle_methods():
    public = {
        name for name in vars(memory_remains.Memory)
        if not name.startswith("_") and callable(getattr(memory_remains.Memory, name))
    }

    assert public == {"from_workspace", "search", "get", "curator", "close"}


def test_the_auto_recall_helper_is_gone():
    # Removed in 0.2.0 (CHANGELOG.md › Removed): it injected search results into the prompt,
    # which upstream never does; a LangGraph host uses the host kit's tools instead.
    import memory_remains.adapters
    import memory_remains.adapters.langgraph as adapter

    for module in (memory_remains.adapters, adapter):
        assert not hasattr(module, "LangGraphMemoryRecall")
        assert not hasattr(module, "format_memory_context")


def test_the_root_curation_error_covers_its_subclasses():
    assert issubclass(CurationUnavailableError, memory_remains.CurationError)
    assert issubclass(CurationConflictError, memory_remains.CurationError)


def test_import_memory_remains_works_without_fcntl(tmp_path):
    # fcntl is POSIX-only; the promotion guard imports it lazily (plug-and-play on Windows).
    script = (
        "import sys\n"
        "sys.modules['fcntl'] = None\n"
        "sys.modules['msvcrt'] = None\n"
        "import memory_remains\n"
        "from memory_remains.consolidation import acquire_short_term_promotion_lock\n"
        f"config = memory_remains.MemoryConfig(workspace_dir={str(tmp_path)!r})\n"
        "with acquire_short_term_promotion_lock(config, 0) as lock:\n"
        "    assert lock.acquired\n"
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=Path(memory_remains.__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert completed.returncode == 0, completed.stderr
