"""Compare flush admission for identical usage, transcript-size and workspace inputs."""

import json
import os
from pathlib import Path
import shutil

import pytest

from equivalence.harness import _validate_reference
from equivalence.targets.current.compare import PIN, _run_native_suite
from memory_core.memory_flush import (
    SESSION_TOTAL_TOKENS_VERSION, build_memory_flush_plan, resolve_memory_flush_runtime_accounting,
)

OWNER = "agent:main:main"
WINDOW = 128_000
BYTE_LIMIT = 2048
# 128,000 context tokens minus a 20,000 reserve and 4,000 early-flush margin.
TOKEN_LIMIT = 104_000
CASES = [
    ("tokens-below", TOKEN_LIMIT - 1, 0, True, None, False),
    ("tokens-at", TOKEN_LIMIT, 0, True, None, True),
    ("tokens-above", TOKEN_LIMIT + 1, 0, True, None, True),
    ("bytes-below", 1, BYTE_LIMIT - 1, True, None, False),
    ("bytes-at", 1, BYTE_LIMIT, True, None, True),
    ("bytes-above", 1, BYTE_LIMIT + 1, True, None, True),
    ("missing", None, 0, True, None, False),
    ("missing-with-large-transcript", None, BYTE_LIMIT, True, None, True),
    ("read-only", TOKEN_LIMIT, BYTE_LIMIT, False, None, False),
    ("same-cycle", TOKEN_LIMIT, BYTE_LIMIT, True, 2, False),
    ("previous-cycle", TOKEN_LIMIT, BYTE_LIMIT, True, 1, True),
]


@pytest.mark.parametrize("backend", ["sdk", "openclaw"])
def test_flush_admission_at_boundaries(tmp_path, backend):
    cases = []
    for name, tokens, size, writable, previous, _ in CASES:
        entry = {"sessionId": "boundary-case", "updatedAt": 10, "compactionCount": 2}
        if tokens is not None:
            entry.update(totalTokens=tokens, totalTokensFresh=True, totalTokensVersion=SESSION_TOTAL_TOKENS_VERSION)
        if previous is not None:
            entry["memoryFlush"] = {"kind": "succeeded", "compactionCount": previous}
        cases.append({"name": name, "entry": entry, "bytes": size, "writable": writable})
    for key, flag in [("agent:main:dashboard:incognito-sample", False), (OWNER, True)]:
        cases.append({"name": "private-flag" if flag else "private-key", "key": key,
                      "entry": {"sessionId": "boundary-case", "compactionCount": 2, "incognito": flag},
                      "writable": True, "bytes": BYTE_LIMIT})
    if backend == "sdk":
        plan = build_memory_flush_plan(workspace_dir=tmp_path, context_window_tokens=WINDOW,
                                      force_flush_transcript_bytes=BYTE_LIMIT, soft_threshold_tokens=4000)
        decisions = {
            case["name"]: resolve_memory_flush_runtime_accounting(
                entry=case["entry"], plan=plan, context_window_tokens=WINDOW, transcript_byte_size=case["bytes"],
                memory_flush_writable=case["writable"], session_key=case.get("key", OWNER),
            ).decision.should_flush for case in cases
        }
    else:
        checkout = os.environ.get("OPENCLAW_ORACLE_REPO")
        if not checkout:
            pytest.skip("Set OPENCLAW_ORACLE_REPO to run the pinned OpenClaw comparison")
        node = Path(shutil.which("node") or "")
        reference = _validate_reference(Path(checkout), node, PIN)
        assert reference["tree"] == PIN["tree"] and reference["nodeVersion"] == "v" + PIN["releaseNode"]
        (tmp_path / "cases.json").write_text(json.dumps({"cases": cases, "window": WINDOW, "byteLimit": BYTE_LIMIT}))
        env = {"HOME": str(tmp_path), "PATH": str(node.parent) + os.pathsep + os.defpath,
               "TZ": "UTC", "FLUSH_CASE_DIR": str(tmp_path)}
        _run_native_suite(Path(checkout), node, env, "src/auto-reply/reply",
                          Path(__file__).with_name("openclaw_flush_threshold.probe.ts"), "--pool=forks")
        decisions = json.loads((tmp_path / "decisions.json").read_bytes())
    assert decisions == {**{name: expected for name, *_, expected in CASES},
                         "private-flag": False, "private-key": False}
