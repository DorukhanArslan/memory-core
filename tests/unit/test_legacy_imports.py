"""Check both public import paths in fresh interpreters."""

from pathlib import Path
import subprocess
import sys

import pytest

from memory_remains.project_name import LEGACY_PACKAGE_NAME, PACKAGE_NAME


ROOT = Path(__file__).resolve().parents[2]


def run(*args):
    result = subprocess.run(
        [sys.executable, "-B", *args], cwd=ROOT, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize("legacy_first", [True, False])
def test_imports_share_classes_state_and_canonical_specs(legacy_first):
    first, second = LEGACY_PACKAGE_NAME, PACKAGE_NAME
    if not legacy_first:
        first, second = second, first
    run("-c", f"""
import sys
from importlib import import_module
import {first} as first
assert "{PACKAGE_NAME}.adapters.langgraph" not in sys.modules
import {first}.adapters.langgraph as adapter
import {second} as second
import {second}.adapters.langgraph as other
from {first}.host.kit import HostKit

assert first is second
assert first.Memory is second.Memory
assert adapter is other
assert HostKit is second.HostKit
for suffix in ("", ".client", ".host", ".host.kit", ".adapters.langgraph"):
    canonical = "{PACKAGE_NAME}" + suffix
    module = import_module(canonical)
    assert import_module("{LEGACY_PACKAGE_NAME}" + suffix) is module
    assert module.__name__ == module.__spec__.name == canonical
""")


def test_legacy_heartbeat_repair_command():
    help_text = run("-m", f"{LEGACY_PACKAGE_NAME}.heartbeat_repair", "--help")
    assert "--store-path" in help_text and "--retire" in help_text


def test_old_public_symbol_names_still_resolve():
    from memory_core import MEMORY_CORE_WORKSPACE_LAYOUT
    from memory_core.client import initialize_memory_core_workspace
    from memory_core.runtime_context_prompt import MEMORY_CORE_RUNTIME_CONTEXT_CUSTOM_TYPE
    from memory_core.runtime_identity import MEMORY_CORE_RUNTIME_IDENTITY
    from memory_core.session_corpus import MemoryCoreSessionCorpus

    from memory_remains import MEMORY_REMAINS_WORKSPACE_LAYOUT
    from memory_remains.client import initialize_memory_remains_workspace
    from memory_remains.runtime_identity import MEMORY_REMAINS_RUNTIME_IDENTITY
    from memory_remains.session_corpus import MemoryRemainsSessionCorpus

    assert MEMORY_CORE_WORKSPACE_LAYOUT is MEMORY_REMAINS_WORKSPACE_LAYOUT
    assert initialize_memory_core_workspace is initialize_memory_remains_workspace
    assert MEMORY_CORE_RUNTIME_IDENTITY is MEMORY_REMAINS_RUNTIME_IDENTITY
    assert MEMORY_CORE_RUNTIME_CONTEXT_CUSTOM_TYPE == MEMORY_REMAINS_RUNTIME_IDENTITY.runtime_context_custom_type
    assert MemoryCoreSessionCorpus is MemoryRemainsSessionCorpus
