import importlib
import re
import subprocess
import sys
from pathlib import Path

import memory_core
from memory_core import host
from memory_core.curation import CurationConflictError, CurationUnavailableError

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
    "HeartbeatOutcome",
    "ToolCallRepair",
}

# CHANGELOG.md lists the root handles; docs/host_session_lifecycle.md adds prompt context.
ROOT_API = ROOT_HOST_CLASSES | {
    "__version__",
    "Memory",
    "MemoryConfig",
    "FeatureFlags",
    "EmbeddingProvider",
    "OpenAICompatibleEmbeddingProvider",
    "WorkspaceLayout",
    "MEMORY_CORE_WORKSPACE_LAYOUT",
    "OPENCLAW_COMPAT_LAYOUT",
    "MemoryToolInputError",
    "MemoryToolError",
    "CurationError",
    "UnsafeMemoryPathError",
    "WorkspaceStateMigrationRequiredError",
}


def test_root_exports_exactly_the_host_surface():
    assert len(memory_core.__all__) == len(set(memory_core.__all__))
    assert set(memory_core.__all__) == ROOT_API
    for name in memory_core.__all__:
        assert hasattr(memory_core, name), name


def test_host_kit_classes_have_their_expected_import_paths():
    host_only = {
        "FlushModelExecutor", "FlushModelRoute", "FlushModelSelection", "FlushModelUnavailable",
        "HeartbeatDispatch", "ScheduledHeartbeatWake", "ProviderSummaryRequest", "ProviderTurnExecutor",
    }
    kit_classes = {name for name in host.__all__ if isinstance(getattr(host, name), type)}

    assert kit_classes == ROOT_HOST_CLASSES | host_only
    for name in ROOT_HOST_CLASSES:
        assert getattr(memory_core, name) is getattr(host, name)
    for name in host_only:
        assert not hasattr(memory_core, name)


def test_every_moved_name_is_exported_where_the_changelog_says():
    repo = Path(memory_core.__file__).resolve().parents[1]
    changelog = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    table = changelog.split("### Moved out of the package root", 1)[1].split("\n#", 1)[0]
    rows = [re.match(r"\| `([a-z_.]+)` \| (.+) \|$", line) for line in table.splitlines()]
    moved = {row[1]: re.findall(r"`(\w+)`", row[2]) for row in rows if row}

    assert sum(len(names) for names in moved.values()) == 152
    for module_name, names in moved.items():
        module = importlib.import_module(module_name)
        for name in names:
            assert hasattr(module, name), f"{module_name}.{name}"
            assert name in getattr(module, "__all__", names), f"{module_name}.{name}"


def test_memory_keeps_only_the_core_handle_methods():
    public = {
        name for name in vars(memory_core.Memory)
        if not name.startswith("_") and callable(getattr(memory_core.Memory, name))
    }

    assert public == {"from_workspace", "search", "get", "curator"}


def test_the_auto_recall_helper_is_gone():
    # Removed in 0.2.0 (CHANGELOG.md › Removed): it injected search results into the prompt,
    # which upstream never does; a LangGraph host uses the host kit's tools instead.
    import memory_core.adapters
    import memory_core.adapters.langgraph as adapter

    for module in (memory_core.adapters, adapter):
        assert not hasattr(module, "LangGraphMemoryRecall")
        assert not hasattr(module, "format_memory_context")


def test_the_root_curation_error_covers_its_subclasses():
    assert issubclass(CurationUnavailableError, memory_core.CurationError)
    assert issubclass(CurationConflictError, memory_core.CurationError)


def test_import_memory_core_works_without_fcntl(tmp_path):
    # fcntl is POSIX-only; the promotion guard imports it lazily (plug-and-play on Windows).
    script = (
        "import sys\n"
        "sys.modules['fcntl'] = None\n"
        "sys.modules['msvcrt'] = None\n"
        "import memory_core\n"
        "from memory_core.consolidation import acquire_short_term_promotion_lock\n"
        f"config = memory_core.MemoryConfig(workspace_dir={str(tmp_path)!r})\n"
        "with acquire_short_term_promotion_lock(config, 0) as lock:\n"
        "    assert lock.acquired\n"
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=Path(memory_core.__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert completed.returncode == 0, completed.stderr
