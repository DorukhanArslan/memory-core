"""Compare workspace selection, prompt budgets and the daily-note startup prelude."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil

import pytest

from equivalence.harness import _validate_reference
from equivalence.targets.current.compare import PIN, _run_native_suite
from memory_remains import FeatureFlags, HostKit, Memory, MemoryConfig, SessionState
from memory_remains.bootstrap import (
    build_bootstrap_context_files, build_bootstrap_injection_stats, build_startup_context,
    build_workspace_context, filter_bootstrap_files_for_session, load_workspace_bootstrap_files,
)

CASES = [
    ("main", "agent:main:main", "direct", 8000, 12000),
    ("limited", "agent:main:main", "direct", 173, 260),
    ("group", "agent:main:chat:group:shared", "group", 8000, 12000),
    ("channel", "agent:main:chat:channel:shared", "channel", 8000, 12000),
    ("child", "agent:main:subagent:child", "subagent", 8000, 12000),
    ("scheduled", "agent:main:cron:check", "cron", 8000, 12000),
]
NOW = int(datetime(2026, 12, 12, 12, tzinfo=timezone.utc).timestamp() * 1000)


def observe(root):
    files = load_workspace_bootstrap_files(root)
    results = {}
    for name, _, kind, per_file, total in CASES:
        selected = filter_bootstrap_files_for_session(files, kind, root=root)
        budget = build_bootstrap_context_files(selected, max_chars=per_file, total_max_chars=total)
        results[name] = {
            "selected": [f.name for f in selected],
            "context": [{"path": f.path, "content": f.content} for f in budget.files],
            "warnings": list(budget.warnings),
            "stats": [s.to_openclaw_report() for s in build_bootstrap_injection_stats(selected, budget.files)],
        }
    results["daily"] = [build_startup_context(root, now_ms=NOW, max_file_chars=cap, max_total_chars=total)
                        for cap, total in [(1200, 2800), (48, 150)]]
    return results


PROJECTS = ["example.org/Alpha", "example.org/Beta"]
CURATED = "\n".join((
    "# Facts", "- Global note.", "- Alpha note. <!-- project: Example.Org/Alpha -->",
    "  Alpha continuation.", "- Joint note. <!-- project: example.org/Alpha; example.org/Beta -->",
    "- Broken note. <!-- project: example.org/Beta< -->",
    "- Unclosed note. <!-- project: example.org/Alpha", "# Unscoped section",
))


def project_prompts(root):
    root.mkdir()
    for name in ("MEMORY.md", "USER.md", "AGENTS.md"):
        (root / name).write_text(CURATED.replace("note.", "note in " + name + "."), encoding="utf-8")
    memory = Memory.from_workspace(root, initialize=False,
                                  config=MemoryConfig(workspace_dir=root, flags=FeatureFlags(vector_search=False)))
    session = SessionState.new(session_key="agent:main:main", session_id="projects")
    observed = []
    for count in range(len(PROJECTS) + 1):
        kit = HostKit(memory, active_project_keys=PROJECTS[:count], seed_bootstrap=False)
        turn = kit.before_turn(session)
        shown = {Path(f.path).name: f.content for f in turn.workspace.files
                 if Path(f.path).name in {"MEMORY.md", "USER.md", "AGENTS.md"}}
        for name in ("MEMORY.md", "USER.md"):
            assert f"Global note in {name}." in turn.system_prompt
            assert (f"Alpha note in {name}." in turn.system_prompt) == (count >= 1)
            assert (f"Joint note in {name}." in turn.system_prompt) == (count == 2)
            assert f"Broken note in {name}." not in turn.system_prompt
            assert f"Unclosed note in {name}." not in turn.system_prompt
        assert "Broken note in AGENTS.md." in turn.system_prompt
        observed.append(shown)
    return observed


def check_project_visibility_before_truncation(root):
    root.mkdir()
    for name in ("MEMORY.md", "USER.md"):
        (root / name).write_text(
            f"- Private {name} " + "a" * 600 + " <!-- project: Example.org/Alpha --> "
            + "b" * 600 + f" private tail\n- Shared {name}\n"
        )
    hidden = build_workspace_context(root, max_chars=300, path_style="relative")
    visible = build_workspace_context(
        root, max_chars=300, path_style="relative", active_project_keys=iter(["example.org/Alpha"])
    )
    for name in ("MEMORY.md", "USER.md"):
        assert f"Private {name}" not in hidden.prompt_text
        assert f"Shared {name}" in hidden.prompt_text
        assert f"Private {name}" in visible.prompt_text
    assert "private tail" not in hidden.prompt_text
    assert not hidden.truncated
    assert visible.truncated


def test_workspace_files_for_six_session_and_budget_cases(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    notes = {
        "AGENTS.md": "Answer the current request.\n", "SOUL.md": "Keep this tone 🧠.\n" * 32,
        "MEMORY.md": "Private project note.\n", "USER.md": "Shared profile.\n",
        "memory/2026-12-12.md": "Today the kestrel arrived.\n" * 4,
        "memory/2026-12-11-review.md": "Yesterday's summary.\n",
        "memory/2026-12-09.md": "Outside the date window.\n",
    }
    for name, body in notes.items():
        target = root / name
        target.parent.mkdir(exist_ok=True)
        target.write_text(body, encoding="utf-8")
    sdk = observe(root)
    sdk["projects"] = project_prompts(tmp_path / "projects")
    check_project_visibility_before_truncation(tmp_path / "truncated")
    assert any("Private project note." in f["content"] for f in sdk["main"]["context"])
    for key in ("group", "channel", "child", "scheduled"):
        assert "MEMORY.md" not in sdk[key]["selected"]
        assert all("Private project note." not in f["content"] for f in sdk[key]["context"])
    assert sdk["limited"]["warnings"]
    assert "Yesterday's summary." in sdk["daily"][0] and "Outside the date window." not in sdk["daily"][0]
    checkout = os.environ.get("OPENCLAW_ORACLE_REPO")
    if not checkout:
        pytest.skip("Set OPENCLAW_ORACLE_REPO to run the pinned workspace comparison")
    node = Path(shutil.which("node") or "")
    reference = _validate_reference(Path(checkout), node, PIN)
    assert reference["tree"] == PIN["tree"] and reference["nodeVersion"] == "v" + PIN["releaseNode"]
    (tmp_path / "cases.json").write_text(json.dumps({"now": NOW, "cases": CASES, "projects": PROJECTS}))
    env = {"HOME": str(tmp_path), "PATH": str(node.parent) + os.pathsep + os.defpath,
           "TZ": "UTC", "STARTUP_CASE_DIR": str(tmp_path)}
    _run_native_suite(Path(checkout), node, env, "src/agents",
                      Path(__file__).with_name("openclaw_bootstrap_workspace.probe.ts"), "--pool=forks")
    native = json.loads((tmp_path / "result.json").read_bytes())
    # OpenClaw budgets the text before checking its project marker. The SDK checks the whole entry.
    assert native["truncatedPrivateEntries"] == ["MEMORY.md", "USER.md"]
    for case in sdk:
        assert sdk[case] == native[case], case
