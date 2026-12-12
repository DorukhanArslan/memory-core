"""Run the release comparison suites and retain the result of every collected case."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from equivalence.harness import ROOT, git

# Each file runs a pinned source probe, or checks a property of the Python host
# that the paired probe cannot observe, such as a second writer in another process.
SUITES = {
    "session history, privacy and file selection": (
        "session_reset_prompt_source", "session_memory_reset_source", "session_visibility_source",
        "private_index_source", "archive_read_source", "bootstrap_workspace_source"),
    "compaction and foreground admission": ("compaction_routes_source", "queued_checkpoint_recovery",
                                          "foreground_admission_source", "overflow_limits_source"),
    "flush admission, persistence and cancellation": ("flush_trigger_boundaries", "flush_failure_source",
                                                      "flush_append_source", "flush_cancel_reopen"),
    "index publication, recovery and isolation": ("index_file_source", "index_watch_source",
                                                 "index_rebuild_recovery_source", "memory_safeguards"),
    "search, citations, providers and rankings": ("memory_get_source", "search_deadline_source",
                                                 "hybrid_ranking_source", "embedding_cache_source",
                                                 "provider_selection_source", "cjk_retrieval_source"),
    "dreaming, recall and forget": ("recall_lifecycle_source", "managed_dreaming_source",
                                    "recall_concurrent_publication"),
    "heartbeat jobs and settlement": ("heartbeat_migration_source", "heartbeat_due_source", "automation_result_source",
                                      "ordinary_job_history_source", "restart_recipient_source"),
    "reminders and pre-reply project memory": ("standing_intents_source", "pre_reply_project_source",
                                             "optional_trigger_source"),
    "trust and pattern masking": ("turn_trust_masking_source",),
}
# Decisions still needed even when every listed suite passes. Remove an entry only
# when its executable comparison or explicit release boundary is recorded.
OPEN_BEHAVIORS = (
    "Restart recipient with the scheduler disabled",
)


def summarize(junit: Path, suites, missing):
    cases = {name: [] for names in suites.values() for name in names}
    for row in ET.parse(junit).iterfind(".//testcase"):
        module = row.get("classname", "").split(".")
        name = next((part[5:] for part in module if part.startswith("test_") and part[5:] in cases), None)
        if name is None:
            raise ValueError(f"Unexpected release test module: {row.get('classname')}")
        status = next((tag for tag in ("error", "failure", "skipped") if row.find(tag) is not None), "passed")
        cases[name].append({"test": row.get("name"), "status": status})
    results = {}
    for group, names in suites.items():
        incomplete = [name for name in names if name in missing or not cases[name]]
        passed = not incomplete and all(row["status"] == "passed" for name in names for row in cases[name])
        results[group] = {"passed": passed, "missing": incomplete, "suites": {name: cases[name] for name in names}}
    return results


def run_release_suites(checkout: Path, node: Path):
    tracked = ("tests/integration", "tests/unit", "tests/conftest.py", "pyproject.toml")
    def identity():
        if git(ROOT, "status", "--porcelain", "--untracked-files=all", "--", *tracked):
            raise ValueError("Commit the release tests before scoring")
        return git(ROOT, "rev-parse", "HEAD:tests")

    before = identity()
    names = sorted({name for group in SUITES.values() for name in group})
    files = {name: ROOT / "tests/integration" / f"test_{name}.py" for name in names}
    missing = [name for name in names if not files[name].is_file()]
    paths = [str(path) for name, path in files.items() if name not in missing]
    if not paths:
        raise ValueError("No release comparison tests are available")
    with tempfile.TemporaryDirectory(prefix="memory-release-tests-") as scratch:
        report = Path(scratch) / "results.xml"
        env = {**os.environ, "OPENCLAW_ORACLE_REPO": str(checkout),
               "PATH": str(node.parent) + os.pathsep + os.environ["PATH"], "PYTEST_ADDOPTS": ""}
        process = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                  "--junitxml", str(report), *paths], cwd=ROOT, env=env)
        if process.returncode not in (0, 1) or not report.is_file():
            raise RuntimeError(f"Release comparison collection or execution failed ({process.returncode})")
        groups = summarize(report, SUITES, missing)
    if identity() != before:
        raise ValueError("Release tests changed during measurement")
    return {"testTree": before, "groups": groups, "open": list(OPEN_BEHAVIORS),
            "passed": process.returncode == 0 and not OPEN_BEHAVIORS and all(g["passed"] for g in groups.values())}
