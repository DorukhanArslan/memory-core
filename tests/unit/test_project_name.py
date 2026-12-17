"""Distribution, import and display names, and the script that renames the project.

pyproject.toml declares the name; ``scripts/rename_project.py --check`` keeps the package
directory, the constant module, pyproject.toml, uv.lock and the runtime code consistent with it,
and ``--to`` renames the whole tree. Each rename here runs on a copy of the tracked tree, and
this file, like the script, spells no project name: both read it from the declaration.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rename_project.py"
# This identifier also names the legacy Python import when written with an underscore.
UPSTREAM_COMPONENT = "memory-core"
PROBE_DIST, PROBE_DISPLAY = "probe-kit", "Probe Kit"

# Runs inside a renamed tree: the package imports under its new name, and the constant module,
# the runtime identity and the console report the new name forms.
PROBE = """
import json

import demo
import memory_core
import probe_kit
from probe_kit import project_name
from probe_kit.runtime_identity import PROBE_KIT_RUNTIME_IDENTITY as identity
from probe_kit.bootstrap.classification import (
    OPENCLAW_BUILTIN_MEMORY_PLUGIN_ID,
    _builtin_memory_runtime_available,
)

print(json.dumps({
    "legacy_import": memory_core is probe_kit,
    "names": [
        project_name.DIST_NAME,
        project_name.DISPLAY_NAME,
        project_name.PACKAGE_NAME,
        project_name.UPPER_NAME,
        project_name.ENV_PREFIX,
        project_name.STATE_DIRNAME,
    ],
    "identity": [identity.runtime_context_begin, identity.heartbeat_transcript_prompt],
    "console": [demo.CONSOLE_TITLE, demo.NOTEBOOK_DIR_ENV],
    "upstream_plugin": [OPENCLAW_BUILTIN_MEMORY_PLUGIN_ID,
        _builtin_memory_runtime_available({"plugins": {"slots": {"memory": "memory-core"}}})],
}))
"""


def _load_script():
    spec = importlib.util.spec_from_file_location("rename_project_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rename_project = _load_script()


def _run(tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "scripts/rename_project.py", *args],
        cwd=tree,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )


def _copy_tracked_tree(target: Path) -> Path:
    for path in rename_project.tracked_files(ROOT):
        source = ROOT / path
        if source.is_file():
            (target / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / path)
    subprocess.run(["git", "init", "-q"], cwd=target, check=True)
    subprocess.run(["git", "add", "-A", "-f"], cwd=target, check=True)
    _commit(target)
    return target


def _commit(tree: Path) -> None:
    """Commit the tree as it is: a rename starts from a clean one."""
    subprocess.run(["git", "add", "-A"], cwd=tree, check=True)
    subprocess.run(
        ["git", "-c", "user.name=probe", "-c", "user.email=probe@example.invalid"]
        + ["commit", "-q", "-m", "probe"],
        cwd=tree,
        check=True,
    )


def _tree_bytes(tree: Path) -> dict[str, bytes]:
    return {
        path: (tree / path).read_bytes()
        for path in rename_project.tracked_files(tree)
        if (tree / path).is_file()
    }


def _protected_by_file(tree: Path) -> dict[str, list[str]]:
    found = {}
    for path, data in _tree_bytes(tree).items():
        spans = rename_project.protected_spans(data.decode("utf-8", errors="replace"))
        if spans:
            text = data.decode("utf-8", errors="replace")
            found[path] = [text[start:end] for start, end in spans]
    return found


@pytest.fixture(scope="module")
def probe_tree(tmp_path_factory) -> Path:
    tree = _copy_tracked_tree(tmp_path_factory.mktemp("probe"))
    result = _run(tree, "--to", PROBE_DIST, "--display", PROBE_DISPLAY)
    assert result.returncode == 0, result.stdout + result.stderr
    return tree


def test_the_tree_passes_the_name_check():
    result = _run(ROOT, "--check")

    assert result.returncode == 0, result.stdout + result.stderr


def test_full_rename_updates_the_install_command_and_preserves_repository_links(probe_tree):
    readme = (probe_tree / "README.md").read_text(encoding="utf-8")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert f"pip install {PROBE_DIST}==" in readme
    assert "from probe_kit import " in readme
    assert "from memory_core import " in readme
    assert project["urls"]["Repository"] + "/" in readme
    assert "https://www.metallica.com/songs/the-memory-remains.html" in readme
    renamed = tomllib.loads((probe_tree / "pyproject.toml").read_text())
    assert renamed["project"]["urls"] == project["urls"]
    targets = renamed["tool"]["hatch"]["build"]["targets"]
    assert targets["wheel"]["packages"] == ["probe_kit", "memory_core"]
    assert "memory_core" in targets["sdist"]["only-include"]


def test_distribution_name_in_public_labels_follows_the_new_display_name():
    old = rename_project.ProjectName("sample-dist", "Sample SDK", "sample_sdk")
    shared = rename_project.ProjectName.for_rename("sample-dist", "sample-dist")
    new = rename_project.ProjectName.for_rename(PROBE_DIST, PROBE_DISPLAY)
    for label in ("# {}", '<img alt="{}">', '<img alt="{} logo">', "<title>{}</title>", '<text x="3">{}</text>'):
        text = label.format(old.dist)
        assert rename_project.rewrite_text(text, old, new, python=False) == label.format(new.display)
        assert rename_project.rewrite_text(text, shared, new, python=False) == label.format(new.display)
    for install in ("pip install {}==1.0", "https://pypi.org/project/{}/", "Install `{}`"):
        text = install.format(old.dist)
        assert rename_project.rewrite_text(text, old, new, python=False) == install.format(new.dist)


def test_dreaming_job_protocol_preserves_only_the_upstream_spellings():
    old = rename_project.ProjectName.for_rename(UPSTREAM_COMPONENT, UPSTREAM_COMPONENT)
    new = rename_project.ProjectName.for_rename(PROBE_DIST, PROBE_DISPLAY)
    fixed = [
        "memory-core:memory-dreaming-promotion",
        "[managed-by=memory-core.dreaming.light]",
        "__openclaw_memory_core_rem_sleep__",
        '_mapping(_mapping(config.get("plugins")).get("entries")).get("memory-core")',
        "memory-core: short-term dreaming processed",
        "memory-core: removed 3 managed dreaming cron job(s).",
    ]
    for text in fixed:
        assert rename_project.rewrite_text(text, old, new, python=False) == text
    for text in (
        "memory-core:memory-dreaming-promotion-v2", "[managed-by=memory-core.dreaming.custom]",
        "__openclaw_memory_core_rem_sleep__extra", 'settings.get("memory-core")',
        "memory-core: short-term dreaming processed asynchronously", "memory-core: removed 3 user jobs.",
    ):
        assert rename_project.rewrite_text(text, old, new, python=False) != text
    notice = "memory-core: historical dreaming cron jobs require repair; run memory_core.tools.repair()."
    assert rename_project.rewrite_text(notice, old, new, python=False) == notice.replace(
        "memory_core.tools", "probe_kit.tools"
    )


def test_a_rename_preserves_locked_dependencies_with_an_empty_offline_uv_cache(tmp_path, monkeypatch):
    tree = _copy_tracked_tree(tmp_path / "tree")
    original = tomllib.loads((tree / rename_project.LOCKFILE).read_text(encoding="utf-8"))
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "empty-uv-cache"))
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_PYTHON", sys.executable)
    monkeypatch.setenv("UV_PYTHON_DOWNLOADS", "never")

    result = _run(tree, "--to", PROBE_DIST, "--display", PROBE_DISPLAY)

    assert result.returncode == 0, result.stdout + result.stderr
    renamed = tomllib.loads((tree / rename_project.LOCKFILE).read_text(encoding="utf-8"))
    assert {key: value for key, value in renamed.items() if key != "package"} == {
        key: value for key, value in original.items() if key != "package"
    }
    assert [entry for entry in renamed["package"] if entry["source"] != {"editable": "."}] == [
        entry for entry in original["package"] if entry["source"] != {"editable": "."}
    ]
    assert _run(tree, "--check").returncode == 0
    uv = shutil.which("uv")
    if uv is not None:
        lock_check = subprocess.run(
            [uv, "lock", "--check", "--offline", "--quiet"],
            cwd=tree,
            capture_output=True,
            text=True,
            check=False,
        )
        assert lock_check.returncode == 0, lock_check.stdout + lock_check.stderr


def test_a_probe_rename_renames_the_package_and_every_derived_name(probe_tree):
    probe = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=probe_tree,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )

    assert probe.returncode == 0, probe.stderr
    assert json.loads(probe.stdout) == {
        "legacy_import": True,
        "names": ["probe-kit", "Probe Kit", "probe_kit", "PROBE_KIT", "PROBE_KIT_", ".probe-kit"],
        "identity": ["<<<BEGIN_PROBE_KIT_INTERNAL_CONTEXT>>>", "[Probe Kit heartbeat poll]"],
        "console": ["Probe Kit · Memory console", "PROBE_KIT_NOTEBOOK_DIR"],
        "upstream_plugin": [UPSTREAM_COMPONENT, True],
    }
    assert rename_project.read_declaration(probe_tree) == rename_project.ProjectName.for_rename(
        PROBE_DIST, PROBE_DISPLAY
    )
    assert _run(probe_tree, "--check").returncode == 0


def test_a_probe_rename_leaves_no_old_spelling_and_every_upstream_spelling(probe_tree):
    old = rename_project.read_declaration(ROOT)
    renamed = _tree_bytes(probe_tree)
    stale = {
        path: [match.group() for match in rename_project.name_matches(text, old)]
        for path, text in rename_project.read_texts(probe_tree).items()
    }

    assert {path: found for path, found in stale.items() if found} == {}
    assert not (probe_tree / old.package).exists()
    assert _protected_by_file(probe_tree) == {
        path.replace(f"{old.package}/", "probe_kit/", 1)
        if path.startswith(f"{old.package}/")
        else path: spans
        for path, spans in _protected_by_file(ROOT).items()
    }
    original = _tree_bytes(ROOT)
    # The real renamer skips non-UTF-8 data, including authenticated compressed
    # evidence. Its bytes must survive even if a containing package moves.
    text_paths = rename_project.read_texts(ROOT)
    for path, data in original.items():
        if path not in text_paths:
            target = (path.replace(f"{old.package}/", "probe_kit/", 1)
                      if path.startswith(f"{old.package}/") else path)
            assert renamed[target] == data
    untouched = [path for path in original if not rename_project.in_scope(path)]
    assert untouched
    assert {path: renamed[path] == original[path] for path in untouched} == {
        path: True for path in untouched
    }


def test_a_chained_rename_equals_a_direct_one(probe_tree, tmp_path):
    tree = _copy_tracked_tree(tmp_path)
    for args in (
        ("--to", "probe-a", "--display", "Probe A"),
        ("--to", "probe-b"),
        ("--to", PROBE_DIST, "--display", PROBE_DISPLAY),
    ):
        result = _run(tree, *args)
        assert result.returncode == 0, (args, result.stdout + result.stderr)
        _commit(tree)

    direct, detour = _tree_bytes(probe_tree), _tree_bytes(tree)
    assert sorted(detour) == sorted(direct)
    assert [path for path in direct if detour[path] != direct[path]] == []


def test_a_rename_cannot_replace_the_legacy_import(tmp_path):
    tree = _copy_tracked_tree(tmp_path)
    result = _run(tree, "--to", UPSTREAM_COMPONENT)
    assert result.returncode == 1
    assert "memory_core is reserved for the legacy import" in result.stderr
    assert subprocess.check_output(["git", "status", "--porcelain"], cwd=tree) == b""


def test_the_name_check_requires_the_legacy_import_in_both_archives(tmp_path):
    tree = _copy_tracked_tree(tmp_path)
    pyproject = tree / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace(', "memory_core"', ""))
    assert rename_project.check(tree) == [
        "pyproject.toml: the wheel packages does not hold 'memory_core'",
        "pyproject.toml: the sdist only-include does not hold 'memory_core'",
    ]


def test_a_rename_to_a_name_the_tree_already_spells_is_refused(tmp_path):
    tree = _copy_tracked_tree(tmp_path)

    result = _run(tree, "--to", "memory")

    assert result.returncode == 1
    assert "already spells memory" in result.stderr
    assert subprocess.run(["git", "diff", "--quiet"], cwd=tree, check=False).returncode == 0


def test_the_check_reports_a_drifted_constant_module_and_spelled_names(tmp_path):
    tree = _copy_tracked_tree(tmp_path)
    name = rename_project.read_declaration(tree)
    module = tree / name.package / rename_project.CONSTANT_MODULE
    module.write_text(
        module.read_text(encoding="utf-8").replace(
            f"DISPLAY_NAME = {json.dumps(name.display)}", 'DISPLAY_NAME = "Drift"'
        ),
        encoding="utf-8",
    )
    with (tree / "demo" / "app.py").open("a", encoding="utf-8") as handle:
        handle.write(f'\nSPELLED = "{name.display} Lab"\n')
    # The camel form too, although the oracle runner's upstream local shares it.
    with (tree / "demo" / "static" / "console.js").open("a", encoding="utf-8") as handle:
        handle.write(f'\nexport const SPELLED = "{name.spell("camel")}";\n')

    result = _run(tree, "--check")

    assert result.returncode == 1
    problems = result.stdout.splitlines()
    assert len(problems) == 3, problems
    assert "DISPLAY_NAME" in problems[0]
    assert problems[1].startswith("demo/app.py:")
    assert problems[2].startswith("demo/static/console.js:")


def test_the_check_lists_each_place_a_hand_edited_name_disagrees_with(tmp_path):
    tree = _copy_tracked_tree(tmp_path)
    name = rename_project.read_declaration(tree)
    pyproject = tree / rename_project.PYPROJECT
    pyproject.write_text(
        pyproject.read_text(encoding="utf-8").replace(
            f'\nname = "{name.dist}"\n', f'\nname = "{PROBE_DIST}"\n', 1
        ),
        encoding="utf-8",
    )

    result = _run(tree, "--check")

    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        f"{name.package}/project_name.py: DIST_NAME is {name.dist!r}, the declaration says {PROBE_DIST!r}",
        "pyproject.toml: the dev dependency group does not hold 'probe-kit[demo]'",
        "pyproject.toml: the dev dependency group does not hold 'probe-kit[langgraph]'",
        f"uv.lock: the project's own entry is [{name.dist!r}], not ['probe-kit']",
    ]


def test_import_name_drift_reports_package_paths_independently(tmp_path):
    tree = _copy_tracked_tree(tmp_path)
    name = rename_project.read_declaration(tree)
    pyproject = tree / rename_project.PYPROJECT
    text = pyproject.read_text(encoding="utf-8")
    pyproject.write_text(
        text.replace(f"[tool.{name.package}]", "[tool.probe_kit]"), encoding="utf-8"
    )
    assert rename_project.check(tree) == [
        "the package directory probe_kit/ is missing",
        "pyproject.toml: [tool.hatch.version] path does not hold 'probe_kit/__init__.py'",
        "pyproject.toml: the wheel packages does not hold 'probe_kit'",
        "pyproject.toml: the sdist only-include does not hold 'probe_kit'",
    ]


def test_a_symlink_or_non_utf8_file_that_spells_the_name_stops_the_check_and_a_rename(tmp_path):
    tree = _copy_tracked_tree(tmp_path)
    name = rename_project.read_declaration(tree)
    (tree / "docs" / "package-link").symlink_to(f"../{name.package}")
    (tree / "docs" / "latin1.txt").write_bytes(f"caf\xe9 {name.dist}\n".encode("latin-1"))
    _commit(tree)

    check = _run(tree, "--check")
    rename = _run(tree, "--to", PROBE_DIST)

    assert (check.returncode, rename.returncode) == (1, 1)
    assert check.stdout.splitlines() == [
        "docs/latin1.txt: not UTF-8 text, and it spells the name; a rename cannot rewrite it",
        f"docs/package-link: a symlink to ../{name.package}, which spells the name; a rename"
        " does not rewrite link targets",
    ]
    assert rename.stderr.splitlines()[1:] == check.stdout.splitlines()
    assert subprocess.run(["git", "diff", "--quiet"], cwd=tree, check=False).returncode == 0


def test_a_rename_refuses_uncommitted_changes_and_untracked_files(tmp_path):
    tree = _copy_tracked_tree(tmp_path)
    name = rename_project.read_declaration(tree)
    (tree / name.package / "untracked.py").write_text(
        f"from {name.package} import flags\n", encoding="utf-8"
    )
    with (tree / "README.md").open("a", encoding="utf-8") as handle:
        handle.write("\nAn uncommitted line.\n")
    # A hidden top-level directory holds local tool state, which a rename never changes.
    (tree / ".local").mkdir()
    (tree / ".local" / "state.json").write_text("{}\n", encoding="utf-8")

    result = _run(tree, "--to", PROBE_DIST)

    assert result.returncode == 1
    assert sorted(result.stderr.splitlines()[1:]) == ["README.md", f"{name.package}/untracked.py"]
    assert (tree / name.package / "untracked.py").is_file()


def test_a_rename_that_would_write_an_upstream_spelling_is_refused(tmp_path):
    tree = _copy_tracked_tree(tmp_path)
    assert _run(tree, "--to", "probe-a", "--display", "Probe A").returncode == 0
    _commit(tree)
    with (tree / "docs" / "feature_flags.md").open("a", encoding="utf-8") as handle:
        handle.write("\nProbe A sits here.\n")
    _commit(tree)
    lines = (tree / "docs" / "feature_flags.md").read_text(encoding="utf-8").count("\n")

    result = _run(tree, "--to", "probe-b", "--display", f"OpenClaw {UPSTREAM_COMPONENT}")

    assert result.returncode == 1
    assert f"docs/feature_flags.md:{lines}: OpenClaw {UPSTREAM_COMPONENT}" in result.stderr.splitlines()
    status = ["git", "status", "--porcelain", "--untracked-files=all"]
    assert subprocess.run(status, cwd=tree, capture_output=True, check=True).stdout == b""
