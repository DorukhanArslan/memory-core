"""Compare the saved note and next startup after private and ordinary session resets."""

import json
import os
from pathlib import Path
import shutil

import pytest

from equivalence.harness import _validate_reference
from equivalence.targets.current.compare import PIN, _run_native_suite
from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.bootstrap import build_startup_context
from memory_remains.client import Memory
from memory_remains.host import HostKit
from memory_remains.session_memory import save_session_memory

NOW = 1_797_076_800_000
CASES = [
    ("private-key", "new", "agent:main:dashboard:incognito-sample", False),
    ("private-entry", "reset", "agent:main:private", True),
    ("public", "new", "agent:main:main", False),
]
MESSAGES = [
    {"role": "user", "content": "Record the alderstone schedule."},
    {"role": "assistant", "content": "Alderstone is scheduled for Friday."},
]


def observe(root):
    snapshots = {}
    for label, command, key, incognito in CASES:
        workspace = root / label
        workspace.mkdir()
        cfg = MemoryConfig(workspace_dir=workspace, flags=FeatureFlags(vector_search=False))
        kit = HostKit(Memory.from_workspace(workspace, config=cfg, initialize=False), now_ms=lambda: NOW)
        ending = SessionState(session_key=key, session_id="old", entry={"sessionId": "old", "incognito": incognito})
        reset = kit.on_new_session(ending, command=command, session_id="new", transcript=MESSAGES, source="webchat")
        assert (reset.saved is None) == (label != "public")
        if incognito:
            assert reset.session.entry["incognito"] is True
        files = {p.name: p.read_text() for p in (workspace / "memory").glob("*.md")}
        reopened = Memory.from_workspace(workspace, config=cfg, initialize=False)
        hits = reopened.search("alderstone")["results"]
        assert {hit["path"] for hit in hits} == ({"memory/" + name for name in files} if label == "public" else set())
        startup = build_startup_context(workspace, now_ms=NOW)
        assert reset.reset.startup_context == startup
        snapshots[label] = {"files": files, "startup": startup}
    return snapshots


def test_reset_note_and_startup_prelude(tmp_path):
    sdk = observe(tmp_path)
    assert sdk["private-key"] == sdk["private-entry"] == {"files": {}, "startup": None}
    assert len(sdk["public"]["files"]) == 1 and "Alderstone is scheduled" in sdk["public"]["startup"]
    checkout = os.environ.get("OPENCLAW_ORACLE_REPO")
    if not checkout:
        pytest.skip("Set OPENCLAW_ORACLE_REPO to run the pinned reset comparison")
    node = Path(shutil.which("node") or "")
    reference = _validate_reference(Path(checkout), node, PIN)
    assert reference["tree"] == PIN["tree"] and reference["nodeVersion"] == "v" + PIN["releaseNode"]
    (tmp_path / "cases.json").write_text(json.dumps({"now": NOW, "cases": CASES, "messages": MESSAGES}))
    env = {"HOME": str(tmp_path), "PATH": str(node.parent) + os.pathsep + os.defpath,
           "TZ": "UTC", "RESET_CASE_DIR": str(tmp_path)}
    _run_native_suite(Path(checkout), node, env, "src/hooks/bundled/session-memory",
                      Path(__file__).with_name("openclaw_session_memory_reset.probe.ts"), "--pool=forks")
    assert json.loads((tmp_path / "native.json").read_bytes()) == sdk


@pytest.mark.parametrize("key,flag", [(CASES[0][2], False), (CASES[1][2], True)])
def test_private_capture_never_opens_the_workspace_or_reads_messages(tmp_path, key, flag):
    def messages():
        pytest.fail("read the transcript of an incognito session")
        yield

    root = tmp_path / "never-opened"
    assert save_session_memory(root, session_key=key, incognito=flag, messages=messages()) is None
    assert not root.exists()
