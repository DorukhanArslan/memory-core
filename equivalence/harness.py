"""Strict execution and reporting for the fresh differential acceptance suite.

Missing evidence is never a successful comparison. The full gate requires every
declared acceptance point, while smoke mode compares only registered cases.
"""
from __future__ import annotations

from copy import deepcopy
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from typing import Any, Callable

from equivalence import flush_first_recall, flush_plan_target, heartbeat_scratch_acceptance, secret_boundary_evidence, secret_boundary_inputs
from equivalence import interrupted_turn_acceptance as interrupted_turns
from equivalence import transcript_boundary_acceptance as transcript_family
from equivalence.configured_redaction import IDS as CONFIGURED_IDS, RESOLVED_IDS as CONFIGURED_RESOLVED
from equivalence.configured_redaction_evidence import retain_capture as retain_configured_capture
from equivalence.workspace_case_families import FAMILIES as WORKSPACE_FAMILIES, evidence_family, prepare_bindings, report_key, sdk_validator


ROOT = Path(__file__).resolve().parents[1]
_MAX_OUTPUT_BYTES = 4 * 1024 * 1024
_SHA = re.compile(r"[0-9a-f]{40}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class HarnessError(RuntimeError):
    """A fixed, credential-free diagnostic for unavailable comparison evidence."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.rejected_evidence: dict | None = None


def _json(raw: str) -> Any:
    def invalid_constant(_: str) -> None:
        raise ValueError("non-finite JSON constant")

    return json.loads(raw, parse_constant=invalid_constant)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _committed_digest(checkout: Path, relative: str) -> str:
    try:
        result = subprocess.run(["git", "show", f"HEAD:{relative}"], cwd=checkout,
                                capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise HarnessError("oracle-source-mismatch", "Committed source evidence could not be verified.") from None
    if result.returncode != 0:
        raise HarnessError("oracle-source-mismatch", "The oracle imported source not present in the pinned Git tree.")
    return hashlib.sha256(result.stdout).hexdigest()


def _load(path: Path) -> Any:
    try:
        return _json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        raise HarnessError("manifest-unavailable", "A required suite manifest is missing or invalid.") from None


def _implementation_identity() -> dict[str, Any]:
    digest = hashlib.sha256()
    paths = sorted((ROOT / "memory_core").rglob("*.py"))
    if not paths:
        raise HarnessError("implementation-missing", "Python implementation source evidence is unavailable.")
    for path in paths:
        if path.is_symlink():
            raise HarnessError("implementation-unsafe", "Python implementation source cannot contain symlinks.")
        digest.update(path.relative_to(ROOT).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return {"gitCommit": _command(["git", "rev-parse", "HEAD"], cwd=ROOT),
            "trackedWorkingTreeDirty": bool(_command(
                ["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT)),
            "sourceSha256": digest.hexdigest(), "sourceFiles": len(paths)}


def _adapter_identity() -> dict[str, str]:
    paths = sorted((ROOT / "equivalence").glob("*.py")) + sorted((ROOT / "equivalence").glob("*.mjs"))
    fixture_manifest = ROOT / "equivalence/openclaw.plugin.json"
    if fixture_manifest.is_file():
        paths.append(fixture_manifest)
    for directory in ("host-turn-barrier-provider", "embedding-cache-provider", "prompt-runtime-provider"):
        for name in ("index.mjs", "openclaw.plugin.json"):
            provider_file = ROOT / "equivalence" / directory / name
            if provider_file.is_file():
                paths.append(provider_file)
    return {path.relative_to(ROOT / "equivalence").as_posix(): _digest(path) for path in paths}


def _reference_bindings(checkout: Path, *, cache: bool, publication: bool,
                        reuse_operations: frozenset[str] = frozenset()) -> dict:
    from equivalence.reference_bindings import prepare_reference_bindings

    bindings = (prepare_reference_bindings(checkout, include_cache=True) if cache
                else prepare_reference_bindings(checkout))
    if publication:
        from equivalence.index_bindings import prepare_index_bindings

        extension = prepare_index_bindings(checkout)
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
    if reuse_operations & {"vector-scoring", "exact-path-priority"}:
        from equivalence.vector_bindings import prepare_vector_bindings

        extension = prepare_vector_bindings(checkout)
        if "vector-scoring" not in reuse_operations:
            extension = {key: [row for row in extension[key] if row["parent"].endswith(
                "/manager-search-shared.ts"
            )] for key in ("allowedResolutions", "projectionEvidence")}
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
    if reuse_operations & {"engine-unicode-collation", "hybrid-scoring", "exact-path-priority", "importance-project"}:
        from equivalence.hybrid_bindings import prepare_hybrid_bindings

        extension = prepare_hybrid_bindings(checkout)
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
    if "exact-path-priority" in reuse_operations:
        from equivalence.exact_path_bindings import prepare_exact_path_bindings

        extension = prepare_exact_path_bindings(checkout)
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
    if "importance-project" in reuse_operations:
        from equivalence.importance_project_bindings import prepare_importance_project_bindings

        extension = prepare_importance_project_bindings(checkout)
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
    if "search-contract" in reuse_operations:
        from equivalence.search_contract_bindings import prepare_search_contract_bindings

        extension = prepare_search_contract_bindings(checkout)
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
        bindings["searchContractSourceOwners"] = {key: value for key, value in extension.items()
                                                 if key not in {"allowedResolutions", "projectionEvidence"}}
    if "get-contract" in reuse_operations:
        from equivalence.get_contract_bindings import prepare_get_contract_bindings

        extension = prepare_get_contract_bindings(checkout)
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
        bindings["getContractSourceOwners"] = {key: value for key, value in extension.items()
                                              if key not in {"allowedResolutions", "projectionEvidence"}}
    if "deadline-partial" in reuse_operations:
        from equivalence.deadline_partial_bindings import prepare_deadline_partial_bindings

        extension = prepare_deadline_partial_bindings(checkout)
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
        bindings["deadlinePartialSourceOwners"] = {key: value for key, value in extension.items()
                                                  if key not in {"allowedResolutions", "projectionEvidence"}}
    if "session-contract" in reuse_operations:
        from equivalence.session_admission_bindings import prepare_session_admission_bindings

        extension = prepare_session_admission_bindings(checkout)
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
        bindings["sessionAdmissionSourceOwners"] = {key: value for key, value in extension.items()
                                                   if key not in {"allowedResolutions", "projectionEvidence"}}
    if reuse_operations:
        from equivalence.reuse_bindings import prepare_reuse_bindings

        extension = prepare_reuse_bindings(
            checkout, bootstrap="bootstrap-budget" in reuse_operations,
            flush=bool(reuse_operations & {"flush-contract", "flush-target", "engine-numeric-boundaries"}),
            session="session-projection" in reuse_operations,
        )
        for key in ("allowedResolutions", "projectionEvidence"):
            bindings.setdefault(key, []).extend(extension[key])
    resolutions = [(entry["parent"], entry["specifier"])
                   for entry in bindings.get("allowedResolutions", [])]
    if len(resolutions) != len(set(resolutions)):
        raise ValueError("Native binding projections conflict.")
    return bindings


def _command(args: list[str], *, cwd: Path | None = None) -> str:
    try:
        result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise HarnessError("preflight-failed", "A required preflight command could not complete.") from None
    if result.returncode != 0:
        raise HarnessError("preflight-failed", "A required preflight command failed.")
    return result.stdout.strip()


def _version(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", value)
    if match is None:
        raise HarnessError("node-unsupported", "Node did not report a supported release version.")
    return tuple(int(part) for part in match.groups())


def _supports_node(version: str, ranges: str) -> bool:
    """Evaluate the simple comparator ranges in the pinned release contract."""
    parsed = _version(version)
    for alternative in ranges.split("||"):
        comparisons = re.findall(r"(>=|<=|>|<|=)?\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?", alternative)
        residue = re.sub(r"(>=|<=|>|<|=)?\s*\d+(?:\.\d+)?(?:\.\d+)?", "", alternative)
        if not comparisons or residue.strip():
            raise HarnessError("node-range-invalid", "The reference Node range is not supported by this gate.")
        accepted = True
        for operator, major, minor, patch in comparisons:
            bound = (int(major), int(minor or 0), int(patch or 0))
            checks = {">=": parsed >= bound, ">": parsed > bound, "<=": parsed <= bound,
                      "<": parsed < bound, "=": parsed == bound, "": parsed == bound}
            accepted = accepted and checks[operator]
        if accepted:
            return True
    return False


def _validate_reference(checkout: Path, node: Path, target: dict[str, Any]) -> dict[str, Any]:
    commit, tag = target.get("commit"), target.get("tag")
    if (not isinstance(commit, str) or not _SHA.fullmatch(commit)
            or not isinstance(tag, str) or not re.fullmatch(r"v\d+\.\d+\.\d+", tag)):
        raise HarnessError("reference-contract-invalid", "The suite requires an exact release and Git commit.")
    if not checkout.is_dir() or not (checkout / ".git").exists():
        raise HarnessError("reference-missing", "An actual pinned OpenClaw Git checkout is required.")
    actual = _command(["git", "rev-parse", "HEAD"], cwd=checkout)
    if actual != commit:
        raise HarnessError("reference-commit-mismatch", "The reference checkout is at the wrong Git commit.")
    top = Path(_command(["git", "rev-parse", "--show-toplevel"], cwd=checkout)).resolve()
    if top != checkout.resolve():
        raise HarnessError("reference-root-mismatch", "The reference path must identify the checkout root.")
    if _command(["git", "status", "--porcelain", "--untracked-files=no"], cwd=checkout):
        raise HarnessError("reference-dirty", "The reference checkout has modified tracked files.")
    package = _load(checkout / "package.json")
    if not isinstance(package, dict) or package.get("version") != tag.removeprefix("v"):
        raise HarnessError("reference-version-mismatch", "The reference package version differs from the release contract.")
    if not node.is_file() or not os.access(node, os.X_OK):
        raise HarnessError("node-missing", "An executable Node binary is required.")
    actual_node = _command([str(node), "--version"])
    ranges = target.get("nodeRanges")
    if isinstance(ranges, list):
        ranges = " || ".join(ranges)
    if not isinstance(ranges, str) or not _supports_node(actual_node, ranges):
        raise HarnessError("node-unsupported", "Node is outside the pinned release's supported range.")
    minimum = target.get("nodeMin")
    if not isinstance(minimum, str) or _version(actual_node) < _version(minimum):
        raise HarnessError("node-unsupported", "Node is below the suite's minimum supported version.")
    package_ranges = package.get("engines", {}).get("node")
    if not isinstance(package_ranges, str) or not _supports_node(actual_node, package_ranges):
        raise HarnessError("node-unsupported", "Node is outside the reference package's supported range.")
    return {"tag": tag, "commit": actual, "tree": _command(["git", "rev-parse", "HEAD^{tree}"], cwd=checkout),
            "nodeVersion": actual_node, "packageVersion": package["version"],
            "packageSha256": _digest(checkout / "package.json")}


def _validate_scope(scope: Any, cases: Any) -> tuple[list[dict], dict[str, set[str]]]:
    if not isinstance(scope, dict) or scope.get("schemaVersion") != 1:
        raise HarnessError("scope-invalid", "A versioned acceptance scope is required.")
    requirements = scope.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        raise HarnessError("scope-invalid", "The acceptance scope cannot be empty.")
    points: dict[str, set[str]] = {}
    all_points: set[str] = set()
    for requirement in requirements:
        if (not isinstance(requirement, dict) or not isinstance(requirement.get("id"), str)
                or not requirement["id"] or requirement["id"] in points
                or type(requirement.get("required")) is not bool):
            raise HarnessError("scope-invalid", "Requirement identifiers must be unique and explicit.")
        acceptance = requirement.get("acceptance")
        if not isinstance(acceptance, list) or not acceptance:
            raise HarnessError("scope-invalid", "Each requirement needs explicit acceptance points.")
        ids: set[str] = set()
        for point in acceptance:
            if (not isinstance(point, dict) or not isinstance(point.get("id"), str)
                    or not point["id"] or point["id"] in all_points
                    or not isinstance(point.get("description"), str) or not point["description"]):
                raise HarnessError("scope-invalid", "Acceptance point identifiers must be unique and described.")
            ids.add(point["id"])
            all_points.add(point["id"])
        points[requirement["id"]] = ids
    if not any(row["required"] for row in requirements):
        raise HarnessError("scope-invalid", "The full gate needs at least one mandatory requirement.")
    if not isinstance(cases, list) or not cases:
        raise HarnessError("cases-invalid", "At least one actual differential case is required.")
    case_ids: set[str] = set()
    for case in cases:
        if (not isinstance(case, dict) or not isinstance(case.get("id"), str)
                or not case["id"] or case["id"] in case_ids
                or case.get("requirement") not in points
                or not isinstance(case.get("operation"), str) or not case["operation"]
                or "input" not in case or not isinstance(case.get("covers"), list)
                or any(not isinstance(point, str) for point in case["covers"])
                or len(set(case["covers"])) != len(case["covers"])
                or not set(case["covers"]) <= points[case["requirement"]]):
            raise HarnessError("cases-invalid", "Cases must have unique identities and valid acceptance-point coverage.")
        case_ids.add(case["id"])
    from equivalence.storage_path_acceptance import validate_storage_path_acceptance_registration

    try:
        validate_storage_path_acceptance_registration(cases)
    except (TypeError, ValueError) as error:
        raise HarnessError("cases-invalid", "Path-safety acceptance requires its complete reviewed whole-tool family set.") from error
    from equivalence.compaction_assembly import validate_registration as validate_compaction_restarts
    from equivalence.automation_job_outcomes import validate_registration as validate_job_outcomes
    from equivalence.automation_job_state import validate_registration as validate_jobs_registration
    from equivalence.datetime_boundary_cases import validate_registration as validate_date_boundaries
    from equivalence.datetime_regex_family import validate_registration as validate_datetime_registration
    from equivalence.engine_numeric_family import validate_registration as validate_numeric_registration
    from equivalence.engine_unicode_collation import validate_registration as validate_unicode_registration
    from equivalence.heartbeat_turn_boundaries import validate_registration as validate_heartbeat_exclusions
    from equivalence.heartbeat_turn_outcomes import validate_registration as validate_heartbeat_outcomes
    from equivalence.provider_overflow_cases import validate_registration as validate_provider_overflow
    try:
        secret_boundary_evidence.validate_registration(cases)
        validate_numeric_registration(cases)
        validate_datetime_registration(cases)
        validate_date_boundaries(cases)
        validate_unicode_registration(cases)
        validate_heartbeat_exclusions(cases)
        validate_heartbeat_outcomes(cases)
        heartbeat_scratch_acceptance.validate_registration(cases)
        transcript_family.validate_registration(cases)
        interrupted_turns.validate_registration(cases)
        validate_provider_overflow(cases)
        validate_jobs_registration(cases)
        validate_job_outcomes(cases)
        validate_compaction_restarts(cases)
    except (ValueError, KeyError, TypeError) as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.promotion_ranking_acceptance import validate_promotion_ranking_acceptance
    try:
        validate_promotion_ranking_acceptance(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.promotion_apply_family import validate_registration

    try:
        validate_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.host_restart_session import validate_registration as validate_host_restart_registration

    try:
        validate_host_restart_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.host_update_isolation import validate_registration as validate_host_update_registration

    try:
        validate_host_update_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.host_turn_barrier import validate_registration as validate_host_turn_barrier_registration

    try:
        if any(case.get("operation") == "host-turn-barrier-v4-runtime" for case in cases):
            _validate_host_turn_barrier_v4_registration(cases)
        else:
            validate_host_turn_barrier_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.host_turn_barrier_boundaries import validate_registration as validate_host_turn_barrier_boundaries_registration

    try:
        validate_host_turn_barrier_boundaries_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.index_identity_boundaries import validate_registration as validate_identity_boundary_registration

    try:
        validate_identity_boundary_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.query_sync_outcomes import validate_registration as validate_query_sync_registration

    try:
        validate_query_sync_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.query_sync_boundaries import validate_registration as validate_query_sync_boundary_registration

    try:
        validate_query_sync_boundary_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.forget_index_fence_v6 import validate_registration as validate_forget_index_fence_registration

    try:
        validate_forget_index_fence_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.forget_lineage_outcomes import validate_registration as validate_forget_outcomes

    try:
        validate_forget_outcomes(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.forget_boundaries import validate_registration as validate_forget_boundaries

    try:
        validate_forget_boundaries(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.recall_signals import validate_registration as validate_recall_signals

    try:
        validate_recall_signals(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.embedding_cache_lifecycle import validate_registration as validate_embedding_cache_lifecycle

    try:
        validate_embedding_cache_lifecycle(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.session_reset_boundaries import validate_registration as validate_session_reset_boundaries

    try:
        validate_session_reset_boundaries(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.prompt_runtime_context import validate_registration as validate_prompt_runtime_context

    try:
        validate_prompt_runtime_context(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    from equivalence.prompt_history_repair import validate_registration as validate_prompt_history_repair

    try:
        from equivalence.deep_consolidation import validate_registration as validate_deep_consolidation

        from equivalence.workspace_lock_cases import validate_registration as validate_workspace_locks

        from equivalence.configured_redaction import validate_registration as validate_configured_redaction

        validate_configured_redaction(cases)
        flush_plan_target.validate_registration(cases)
        flush_first_recall.validate_registration(cases)
        validate_workspace_locks(cases)
        validate_deep_consolidation(cases)
        validate_prompt_history_repair(cases)
        for family in dict.fromkeys(WORKSPACE_FAMILIES.values()):
            family.validate_registration(cases)
    except ValueError as error:
        raise HarnessError("cases-invalid", str(error)) from None
    return requirements, points


def _oracle(node: Path, script: Path, checkout: Path, cases: list[dict], timeout: float,
            *, dependencies: dict | None = None, bindings: dict | None = None,
            release_runtime: dict | None = None) -> dict:
    if not script.is_file():
        raise HarnessError("oracle-missing", "The independent TypeScript oracle runner is missing.")
    host_v4_case = len(cases) == 1 and cases[0]["operation"] == "host-turn-barrier-v4-runtime"
    if any(case.get("operation") == "host-turn-barrier-v4-runtime" for case in cases) and not host_v4_case:
        raise HarnessError("host-turn-barrier-v4-capability-invalid", "Host V4 requires one exact isolated dispatch.")
    boundary_case = len(cases) == 1 and cases[0]["operation"] == "host-turn-barrier-boundaries-runtime"
    identity_boundary_case = len(cases) == 1 and cases[0]["operation"] == "index-identity-boundaries-runtime"
    if any(case.get("operation") == "index-identity-boundaries-runtime" for case in cases) and not identity_boundary_case:
        raise HarnessError("identity-boundary-capability-invalid", "Index identity boundaries require one exact isolated dispatch.")
    query_sync_case = len(cases) == 1 and cases[0]["operation"] == "query-sync-outcomes-runtime"
    if any(case.get("operation") == "query-sync-outcomes-runtime" for case in cases) and not query_sync_case:
        raise HarnessError("query-sync-capability-invalid", "Query-sync outcomes require one exact isolated dispatch.")
    query_sync_boundary_case = len(cases) == 1 and cases[0]["operation"] == "query-sync-boundaries-runtime"
    if any(case.get("operation") == "query-sync-boundaries-runtime" for case in cases) and not query_sync_boundary_case:
        raise HarnessError("query-sync-boundary-capability-invalid", "Query-sync boundaries require one exact isolated dispatch.")
    if any(case.get("operation") in {"forget-index-fence-runtime", "forget-index-fence-v2-runtime", "forget-index-fence-v3-runtime", "forget-index-fence-v4-runtime", "forget-index-fence-v5-runtime"} for case in cases):
        raise HarnessError("forget-index-fence-version-invalid", "Original v1/v2/v3/v4/v5 forget/index-fence inputs remain unregistered diagnostics.")
    forget_index_fence_case = len(cases) == 1 and cases[0]["operation"] == "forget-index-fence-v6-runtime"
    if any(case.get("operation") == "forget-index-fence-v6-runtime" for case in cases) and not forget_index_fence_case:
        raise HarnessError("forget-index-fence-capability-invalid", "Forget/index-fence requires one exact isolated dispatch.")
    flush_plan_case = len(cases) == 1 and cases[0]["operation"] == flush_plan_target.OPERATION
    if flush_plan_case:
        try:
            flush_plan_target.validate_case(cases[0])
        except ValueError as error:
            raise HarnessError("cases-invalid", str(error)) from None
    timeout_limit = 240 if flush_plan_case else 180 if boundary_case or query_sync_boundary_case or forget_index_fence_case else 120
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0 < timeout <= timeout_limit:
        raise HarnessError("timeout-invalid", f"The oracle requires a finite timeout of at most {timeout_limit} seconds.")
    if len(cases) == 1 and cases[0]["operation"] in {"automation-job-outcomes-runtime", "compaction-assembly-restart-runtime"}:
        if cases[0]["operation"] == "compaction-assembly-restart-runtime":
            from equivalence.compaction_assembly import run_original
            family = "compaction-context-assembly"
        else:
            from equivalence.automation_job_outcomes import run_original
            family = "automation-job-outcomes"

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", f"{family} requires the pinned release.")
        retained = ROOT / ".equivalence-results" / family
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="native-attempt-", dir=retained))
        try:
            return run_original(cases[0], node, checkout, release_runtime, attempt)
        except Exception as error:
            failure = HarnessError(f"{family}-evidence-invalid", str(error))
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if len(cases) == 1 and cases[0]["operation"] in {"heartbeat-turn-outcomes-runtime", "provider-overflow-host-runtime"}:
        if cases[0]["operation"] == "provider-overflow-host-runtime":
            from equivalence.provider_overflow_native import run_native as run_original
            family = "provider-overflow"
        else:
            from equivalence.heartbeat_turn_outcomes_replay import run_original
            family = "heartbeat-turn-outcomes"

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", f"{family} requires the pinned release.")
        retained = ROOT / ".equivalence-results" / family
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="native-attempt-", dir=retained))
        try:
            return run_original(cases[0], node, checkout, release_runtime, attempt)
        except Exception as error:
            failure = HarnessError(f"{family}-evidence-invalid", str(error))
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if len(cases) == 1 and cases[0]["operation"] == "automation-job-state-runtime":
        from equivalence.automation_job_state_evidence import validate_native
        from equivalence.automation_job_state_native import run_native

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Scheduled memory tasks require the pinned release.")
        retained = ROOT / ".equivalence-results" / "automation-job-state"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="native-attempt-", dir=retained))
        case = cases[0]
        try:
            observed = run_native(case, node=node, checkout=checkout, runtime=release_runtime,
                                  runtime_root=Path(release_runtime["runtimeRoot"]), evidence_directory=attempt)
            validate_native(case, observed["raw"], observed["actual"])
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": [{"id": case["id"], "ok": True, "result": observed["actual"]}],
                    "releaseSources": observed["releaseSources"], "releaseTrace": observed["releaseTrace"],
                    "runtimeDiagnostics": [{"id": case["id"], "rawSnapshots": [observed["raw"]],
                                            "sha256": hashlib.sha256((attempt / "scheduled-task-original/stdout.json").read_bytes()).hexdigest(),
                                            "validationStatus": "verified", "evidenceDirectory": str(attempt)}]}
        except Exception as error:
            failure = HarnessError("automation-job-state-evidence-invalid", "Scheduled memory task execution failed.")
            failure.rejected_evidence = {"caseIds": [case["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if len(cases) == 1 and cases[0]["operation"] == "host-restart-session-runtime":
        from equivalence.host_restart_native import run_native_session_case

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Whole host restart requires its authenticated release runtime.")
        retained = ROOT / ".equivalence-results" / "host-restart-session"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            native = run_native_session_case(cases[0], node, release_runtime, attempt, timeout=timeout)
            if native.get("kind") != "official-release-host-restart-acceptance":
                raise ValueError("The host restart runner returned another capability kind")
            evidence = attempt / "evidence/native-raw.json"
            info = evidence.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16 * 1024 * 1024:
                raise ValueError("Invalid original host restart diagnostic file")
            raw = evidence.read_bytes()
            snapshots = _json(raw.decode("utf-8"))
            if snapshots != native["runtimeDiagnostics"] or not isinstance(snapshots, list) or len(snapshots) != 1:
                raise ValueError("Original restart diagnostics differ from their actual retained file")
            # Only the transport envelope changes. The authenticated original
            # result, full raw owner receipts and protected traces stay intact.
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": native["results"], "releaseSources": native["releaseSources"],
                    "releaseTrace": native["releaseTrace"],
                    "runtimeDiagnostics": [{"id": cases[0]["id"], "sha256": hashlib.sha256(raw).hexdigest(),
                                            "rawSnapshots": snapshots, "validationStatus": "verified"}],
                    "evidenceDirectory": native["evidenceDirectory"]}
        except Exception as error:
            failure = HarnessError("host-restart-evidence-invalid", "Whole host restart execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if len(cases) == 1 and cases[0]["operation"] == "host-update-isolation-runtime":
        from equivalence.host_update_isolation_native import NATIVE_KIND, run_native_case as run_native_update_case

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Whole host update requires its authenticated release runtime.")
        retained = ROOT / ".equivalence-results" / "host-update-isolation"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            native = run_native_update_case(cases[0], node, release_runtime, attempt, timeout=timeout)
            if native.get("kind") != NATIVE_KIND:
                raise ValueError("The host update runner returned another capability kind")
            evidence = attempt / "evidence/native-raw.json"
            info = evidence.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16 * 1024 * 1024:
                raise ValueError("Invalid original host update diagnostic file")
            raw = evidence.read_bytes()
            snapshots = _json(raw.decode("utf-8"))
            if snapshots != native["runtimeDiagnostics"] or not isinstance(snapshots, list) or len(snapshots) != 1:
                raise ValueError("Original update diagnostics differ from their actual retained file")
            # Only the transport envelope changes. The authenticated original
            # result, full raw owner receipts and protected traces stay intact.
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": native["results"], "releaseSources": native["releaseSources"],
                    "releaseTrace": native["releaseTrace"],
                    "runtimeDiagnostics": [{"id": cases[0]["id"], "sha256": hashlib.sha256(raw).hexdigest(),
                                            "rawSnapshots": snapshots, "validationStatus": "verified"}],
                    "evidenceDirectory": native["evidenceDirectory"]}
        except Exception as error:
            failure = HarnessError("host-update-evidence-invalid", "Whole host update execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if len(cases) == 1 and cases[0]["operation"] == "host-turn-barrier-v4-runtime":
        from equivalence.host_turn_barrier_v4 import validate_case
        from equivalence.host_turn_barrier_v4_native import NATIVE_KIND, run_native_case

        try:
            validate_case(cases[0], registered=True)
        except ValueError as error:
            raise HarnessError("cases-invalid", str(error)) from None
        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Host V4 requires its authenticated release runtime.")
        retained = ROOT / ".equivalence-results" / "host-turn-barrier-v4"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            native = run_native_case(cases[0], node, release_runtime, attempt,
                                     reference_root=checkout, timeout=timeout, registered=True)
            if native.get("kind") != NATIVE_KIND:
                raise ValueError("The Host V4 runner returned another original transport kind")
            evidence = attempt / "evidence/native-raw.json"
            info = evidence.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 32 * 1024 * 1024:
                raise ValueError("Invalid original Host V4 diagnostic file")
            raw = evidence.read_bytes()
            snapshots = _json(raw.decode("utf-8"))
            if not _same_json(snapshots, native["runtimeDiagnostics"]) or not isinstance(snapshots, list) or len(snapshots) != 1:
                raise ValueError("Original Host V4 diagnostics differ from their actual retained file")
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": native["results"], "releaseSources": native["releaseSources"],
                    "releaseTrace": native["releaseTrace"],
                    "runtimeDiagnostics": [{"id": cases[0]["id"], "sha256": hashlib.sha256(raw).hexdigest(),
                                            "rawSnapshots": snapshots, "validationStatus": "verified",
                                            "evidenceDirectory": str(attempt)}],
                    "evidenceDirectory": native["evidenceDirectory"]}
        except Exception as error:
            failure = HarnessError("host-turn-barrier-v4-evidence-invalid", "Original Host V4 execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if len(cases) == 1 and cases[0]["operation"] == "host-turn-barrier-runtime":
        from equivalence.host_turn_barrier_native import NATIVE_KIND, run_native_case as run_native_turn_barrier_case

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Whole host turn-barrier requires its authenticated release runtime.")
        retained = ROOT / ".equivalence-results" / "host-turn-barrier"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            native = run_native_turn_barrier_case(cases[0], node, release_runtime, attempt, timeout=timeout)
            if native.get("kind") != NATIVE_KIND:
                raise ValueError("The host turn-barrier runner returned another capability kind")
            evidence = attempt / "evidence/native-raw.json"
            info = evidence.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 32 * 1024 * 1024:
                raise ValueError("Invalid original host turn-barrier diagnostic file")
            raw = evidence.read_bytes()
            snapshots = _json(raw.decode("utf-8"))
            if snapshots != native["runtimeDiagnostics"] or not isinstance(snapshots, list) or len(snapshots) != 1:
                raise ValueError("Original turn-barrier diagnostics differ from their actual retained file")
            # Only the transport envelope changes. The authenticated original
            # result, full raw owner receipts and protected traces stay intact.
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": native["results"], "releaseSources": native["releaseSources"],
                    "releaseTrace": native["releaseTrace"],
                    "runtimeDiagnostics": [{"id": cases[0]["id"], "sha256": hashlib.sha256(raw).hexdigest(),
                                            "rawSnapshots": snapshots, "validationStatus": "verified"}],
                    "evidenceDirectory": native["evidenceDirectory"]}
        except Exception as error:
            failure = HarnessError("host-turn-barrier-evidence-invalid", "Whole host turn-barrier execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if boundary_case:
        from equivalence.host_turn_barrier_boundaries_native import NATIVE_KIND, run_native_case as run_native_boundaries_case

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Whole host turn-barrier boundaries require their authenticated release runtime.")
        retained = ROOT / ".equivalence-results" / "host-turn-barrier-boundaries"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            native = run_native_boundaries_case(cases[0], node, release_runtime, attempt, timeout=timeout)
            if native.get("kind") != NATIVE_KIND:
                raise ValueError("The host turn-barrier boundary runner returned another capability kind")
            evidence = attempt / "evidence/native-raw.json"
            info = evidence.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 32 * 1024 * 1024:
                raise ValueError("Invalid original host turn-barrier boundary diagnostic file")
            raw = evidence.read_bytes()
            snapshots = _json(raw.decode("utf-8"))
            if not _same_json(snapshots, native["runtimeDiagnostics"]) or not isinstance(snapshots, list) or len(snapshots) != 1:
                raise ValueError("Original boundary diagnostics differ from their actual retained file")
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": native["results"], "releaseSources": native["releaseSources"],
                    "releaseTrace": native["releaseTrace"],
                    "runtimeDiagnostics": [{"id": cases[0]["id"], "sha256": hashlib.sha256(raw).hexdigest(),
                                            "rawSnapshots": snapshots, "validationStatus": "verified"}],
                    "evidenceDirectory": native["evidenceDirectory"]}
        except Exception as error:
            failure = HarnessError("host-turn-barrier-boundaries-evidence-invalid", "Whole host turn-barrier boundary execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if identity_boundary_case:
        from equivalence.index_identity_boundaries_native import NATIVE_KIND, run_native_case as run_native_identity_case

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Whole index identity boundaries require their authenticated release runtime.")
        retained = ROOT / ".equivalence-results" / "index-identity-boundaries"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            native = run_native_identity_case(cases[0], node, release_runtime, attempt, timeout=timeout)
            if native.get("kind") != NATIVE_KIND:
                raise ValueError("The index identity boundary runner returned another capability kind")
            evidence = attempt / "evidence/native-raw.json"
            info = evidence.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16 * 1024 * 1024:
                raise ValueError("Invalid original index identity boundary diagnostic file")
            raw = evidence.read_bytes()
            snapshots = _json(raw.decode("utf-8"))
            if not _same_json(snapshots, native["runtimeDiagnostics"]) or not isinstance(snapshots, list) or len(snapshots) != 1:
                raise ValueError("Original boundary diagnostics differ from their actual retained file")
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": native["results"], "releaseSources": native["releaseSources"],
                    "releaseTrace": native["releaseTrace"],
                    "runtimeDiagnostics": [{"id": cases[0]["id"], "sha256": hashlib.sha256(raw).hexdigest(),
                                            "rawSnapshots": snapshots, "validationStatus": "verified"}],
                    "evidenceDirectory": native["evidenceDirectory"]}
        except Exception as error:
            failure = HarnessError("index-identity-boundaries-evidence-invalid", "Whole index identity boundary execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if query_sync_case:
        from equivalence.query_sync_outcomes_native import NATIVE_KIND, run_native_case as run_native_query_sync_case

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Whole query-sync outcomes require their authenticated release runtime.")
        retained = ROOT / ".equivalence-results" / "query-sync-outcomes"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            native = run_native_query_sync_case(cases[0], node, release_runtime, attempt, timeout=timeout)
            if native.get("kind") != NATIVE_KIND:
                raise ValueError("The query-sync outcome runner returned another capability kind")
            evidence = attempt / "evidence/native-raw.json"
            info = evidence.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16 * 1024 * 1024:
                raise ValueError("Invalid original query-sync outcome diagnostic file")
            raw = evidence.read_bytes()
            snapshots = _json(raw.decode("utf-8"))
            if not _same_json(snapshots, native["runtimeDiagnostics"]) or not isinstance(snapshots, list) or len(snapshots) != 1:
                raise ValueError("Original boundary diagnostics differ from their actual retained file")
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": native["results"], "releaseSources": native["releaseSources"],
                    "releaseTrace": native["releaseTrace"],
                    "runtimeDiagnostics": [{"id": cases[0]["id"], "sha256": hashlib.sha256(raw).hexdigest(),
                                            "rawSnapshots": snapshots, "validationStatus": "verified"}],
                    "evidenceDirectory": native["evidenceDirectory"]}
        except Exception as error:
            failure = HarnessError("query-sync-outcomes-evidence-invalid", "Whole query-sync outcome execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if query_sync_boundary_case:
        from equivalence.query_sync_boundaries_native import NATIVE_KIND, run_native_case as run_native_query_sync_case

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Whole query-sync boundaries require their authenticated release runtime.")
        retained = ROOT / ".equivalence-results" / "query-sync-boundaries"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            native = run_native_query_sync_case(cases[0], node, release_runtime, attempt, timeout=timeout)
            if native.get("kind") != NATIVE_KIND:
                raise ValueError("The query-sync boundary runner returned another capability kind")
            evidence = attempt / "evidence/native-raw.json"
            info = evidence.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16 * 1024 * 1024:
                raise ValueError("Invalid original query-sync boundary diagnostic file")
            raw = evidence.read_bytes()
            snapshots = _json(raw.decode("utf-8"))
            if not _same_json(snapshots, native["runtimeDiagnostics"]) or not isinstance(snapshots, list) or len(snapshots) != 1:
                raise ValueError("Original boundary diagnostics differ from their actual retained file")
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": native["results"], "releaseSources": native["releaseSources"],
                    "releaseTrace": native["releaseTrace"],
                    "runtimeDiagnostics": [{"id": cases[0]["id"], "sha256": hashlib.sha256(raw).hexdigest(),
                                            "rawSnapshots": snapshots, "validationStatus": "verified"}],
                    "evidenceDirectory": native["evidenceDirectory"]}
        except Exception as error:
            failure = HarnessError("query-sync-boundaries-evidence-invalid", "Whole query-sync boundary execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if forget_index_fence_case:
        from equivalence.forget_index_fence_v6 import validate_case as validate_forget_index_fence_case

        try:
            validate_forget_index_fence_case(cases[0])
        except ValueError as error:
            raise HarnessError("cases-invalid", str(error)) from None
        from equivalence.forget_index_fence_native import NATIVE_KIND, run_native_case as run_native_forget_index_fence_case

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Whole forget/index-fence requires its authenticated release runtime.")
        retained = ROOT / ".equivalence-results" / "forget-index-fence-v6"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            native = run_native_forget_index_fence_case(
                cases[0], node, release_runtime, attempt, timeout=timeout, checkout=checkout)
            if native.get("kind") != NATIVE_KIND:
                raise ValueError("The forget/index-fence runner returned another capability kind")
            reference, snapshots = _read_forget_index_fence_raw(attempt, "native")
            if not _same_json(snapshots, native["runtimeDiagnostics"]) or not isinstance(snapshots, list) or len(snapshots) != 1:
                raise ValueError("Original forget/index-fence diagnostics differ from their actual retained file")
            return {"kind": "official-release-runtime-comparison", "sources": [],
                    "results": native["results"], "releaseSources": native["releaseSources"],
                    "releaseTrace": native["releaseTrace"],
                    "runtimeDiagnostics": [{"id": cases[0]["id"], "sha256": reference["sha256"],
                                            "rawSnapshotReference": reference, "validationStatus": "verified",
                                            "evidenceDirectory": str(attempt)}],
                    "evidenceDirectory": str(attempt)}
        except Exception as error:
            failure = HarnessError("forget-index-fence-evidence-invalid", "Whole forget/index-fence execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if len(cases) == 1 and cases[0]["operation"] == "workspace-lock-process-runtime":
        from equivalence.workspace_lock_evidence import run_native_case as run_workspace_writers

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Independent writers require the original lock owner.")
        retained = ROOT / ".equivalence-results" / "workspace-locks"
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="native-attempt-", dir=retained))
        try:
            return run_workspace_writers(cases[0], attempt, node, release_runtime)
        except Exception as error:
            failure = HarnessError("workspace-writer-error", "Independent OpenClaw writers could not complete.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    if len(cases) == 1 and cases[0]["operation"] in {"promotion-apply-family-runtime", "deep-consolidation-runtime"}:
        from equivalence.promotion_apply_family_native import run_native_case

        if release_runtime is None:
            raise HarnessError("release-runtime-unavailable", "Whole promotion apply requires its authenticated release runtime.")
        family = "deep-consolidation" if cases[0]["operation"] == "deep-consolidation-runtime" else "promotion-family"
        retained = ROOT / ".equivalence-results" / family
        retained.mkdir(parents=True, exist_ok=True)
        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained)) / "case"
        try:
            return run_native_case(cases[0], node, release_runtime, attempt, timeout=timeout)
        except Exception as error:
            failure = HarnessError("promotion-apply-evidence-invalid", "Whole promotion original execution/authority failed; no retry was made.")
            failure.rejected_evidence = {"caseIds": [cases[0]["id"]], "coverageCredit": False,
                                         "retainedDirectory": str(attempt), "reason": str(error)}
            raise failure from error
    source_policy = len(cases) == 1 and cases[0]["operation"] == "redaction-policy-source"
    budget_units = len(cases) == 1 and cases[0]["operation"] in {"memory-budget-runtime", "memory-budget-apply-runtime"}
    unicode_units = any(case["operation"] == "engine-unicode-collation" for case in cases)
    body = json.dumps({"cases": cases, "dependencies": dependencies,
                       "bindings": bindings}, ensure_ascii=source_policy or budget_units or unicode_units, allow_nan=False)
    # No provider credentials, runtime switches, Node options or user auth state
    # cross into the source-only oracle. There is one dispatch and no retry.
    env = {"PATH": str(node.parent) + os.pathsep + os.defpath, "LANG": "en_US.UTF-8", "TZ": "UTC"}
    process = None
    resources = ExitStack()
    execution = None
    stdout, stderr = "", ""
    try:
        if release_runtime is not None:
            from equivalence.runtime_oracle import ReleaseOracleExecution, RuntimeOracleError

            try:
                context_options = ({"fixture_captures": True}
                                   if len(cases) == 1 and cases[0]["operation"] in {"flush-execution-runtime", flush_plan_target.OPERATION}
                                   else {})
                if len(cases) == 1 and cases[0]["operation"] == flush_plan_target.OPERATION:
                    context_options["flush_plan_target_profile"] = flush_plan_target.profile_for(cases[0], node)
                if len(cases) == 1 and cases[0]["operation"] == "turn-trust-runtime":
                    from equivalence.turn_trust_source_authority import prepare_turn_taint_source_authority

                    context_options["turn_taint_source"] = prepare_turn_taint_source_authority(checkout)
                from equivalence.runtime_oracle import MODEL_RUNTIME_OPERATIONS

                if len(cases) == 1 and cases[0]["operation"] == "forget-lineage-runtime":
                    from equivalence.forget_lineage_profile import prepare_forget_lineage_profile

                    context_options["forget_lineage_profile"] = prepare_forget_lineage_profile(cases[0], node)
                if len(cases) == 1 and cases[0]["operation"] == "forget-boundaries-runtime":
                    from equivalence.forget_boundaries_profile import prepare_forget_boundaries_profile

                    context_options["forget_boundaries_profile"] = prepare_forget_boundaries_profile(cases[0], node)
                if len(cases) == 1 and cases[0]["operation"] in WORKSPACE_FAMILIES:
                    family = WORKSPACE_FAMILIES[cases[0]["operation"]]
                    context_options["dream_phase_profile"] = family.profile_for(cases[0], node)
                if len(cases) == 1 and cases[0]["operation"] == "recall-signals-runtime":
                    from equivalence.recall_signals_profile import prepare_recall_signals_profile

                    context_options["recall_signals_profile"] = prepare_recall_signals_profile(cases[0], node)
                if len(cases) == 1 and cases[0]["operation"] == "session-reset-boundaries-runtime":
                    from equivalence.session_reset_boundaries_profile import prepare_session_reset_boundaries_profile

                    context_options["session_reset_boundaries_profile"] = prepare_session_reset_boundaries_profile(cases[0], node)
                if len(cases) == 1 and cases[0]["operation"] == "prompt-runtime-context-runtime":
                    from equivalence.prompt_runtime_context_profile import prepare_prompt_runtime_context_profile

                    context_options["prompt_runtime_context_profile"] = prepare_prompt_runtime_context_profile(cases[0], node)
                if len(cases) == 1 and cases[0]["operation"] == "prompt-history-repair-runtime":
                    from equivalence.prompt_history_repair_profile import prepare_prompt_history_repair_profile

                    context_options["prompt_history_repair_profile"] = prepare_prompt_history_repair_profile(cases[0], node)
                if len(cases) == 1 and cases[0]["operation"] == "embed-cache-lifecycle-runtime":
                    from equivalence.embedding_cache_lifecycle_profile import prepare_embedding_cache_lifecycle_profile

                    context_options["embedding_cache_profile"] = prepare_embedding_cache_lifecycle_profile(cases[0], node)

                if len(cases) == 1 and cases[0]["operation"] in MODEL_RUNTIME_OPERATIONS:
                    from equivalence.model_runtime_authority import prepare_model_node_authority

                    context_options["model_node_runtime"] = prepare_model_node_authority(node)
                from equivalence.entry_provenance_profile import ENTRY_PROVENANCE_PROFILES, prepare_entry_provenance_profile

                if len(cases) == 1 and cases[0]["operation"] in ENTRY_PROVENANCE_PROFILES:
                    context_options["entry_profile"] = prepare_entry_provenance_profile(cases[0]["operation"], node)
                from equivalence.atomic_publication_profile import (ATOMIC_PUBLICATION_PROFILES, prepare_atomic_publication_profile,
                                                                    prepare_atomic_case_binding)

                if len(cases) == 1 and cases[0]["operation"] in ATOMIC_PUBLICATION_PROFILES:
                    context_options["atomic_profile"] = prepare_atomic_publication_profile(cases[0]["operation"], node)
                    context_options["atomic_case"] = prepare_atomic_case_binding(cases[0])
                if len(cases) == 1 and cases[0]["operation"] == "bootstrap-discovery-runtime":
                    from equivalence.bootstrap_discovery_profile import prepare_bootstrap_discovery_profile

                    context_options["bootstrap_profile"] = prepare_bootstrap_discovery_profile(node)
                from equivalence.memory_budget_profile import MEMORY_BUDGET_PROFILES, prepare_memory_budget_profile

                if len(cases) == 1 and cases[0]["operation"] in MEMORY_BUDGET_PROFILES:
                    context_options["memory_budget_profile"] = prepare_memory_budget_profile(cases[0]["operation"], node)
                if len(cases) == 1 and cases[0].get("input", {}).get("readRace") is not None:
                    from equivalence.get_read_race_profile import prepare_get_read_race_profile

                    context_options["get_read_race_profile"] = prepare_get_read_race_profile(
                        cases[0], Path(release_runtime["runtimeRoot"]),
                    )
                if len(cases) == 1 and cases[0]["operation"] == "promotion-ranking-runtime":
                    from equivalence.promotion_ranking_bindings import prepare_promotion_ranking_profile

                    context_options["promotion_profile"] = prepare_promotion_ranking_profile(node)
                if len(cases) == 1 and cases[0]["operation"] == "promotion-apply-reconcile-runtime":
                    from equivalence.promotion_apply_profile import prepare_promotion_apply_profile

                    context_options["promotion_apply_profile"] = prepare_promotion_apply_profile(node)
                # Only the dedicated cache capability admits these two nested
                # provider files. Older contexts retain plain-filename authority.
                from equivalence.embedding_cache_lifecycle_profile import PROVIDER_ADAPTER_FILES

                cache_provider_files = set(PROVIDER_ADAPTER_FILES) if context_options.get("embedding_cache_profile") else set()
                from equivalence.prompt_runtime_context_profile import PROVIDER_ADAPTER_FILES as PROMPT_PROVIDER_FILES

                prompt_provider_files = set(PROMPT_PROVIDER_FILES) if context_options.get("prompt_runtime_context_profile") else set()
                from equivalence.prompt_history_repair_profile import PROVIDER_ADAPTER_FILES as HISTORY_PROVIDER_FILES

                history_provider_files = set(HISTORY_PROVIDER_FILES) if context_options.get("prompt_history_repair_profile") else set()
                legacy_adapters = {name: digest for name, digest in _adapter_identity().items()
                                   if Path(name).name == name or name in cache_provider_files or name in prompt_provider_files or name in history_provider_files}
                execution = resources.enter_context(ReleaseOracleExecution(
                    release_runtime, legacy_adapters, **context_options))
                # Only this reviewed preload is supplied. User Node options,
                # credentials, proxy/auth state and provider keys stay absent.
                env.update(execution.env)
            except (OSError, ValueError):
                raise HarnessError("runtime-context-invalid", "The verified release execution context is unavailable.") from None
        else:
            # Broad native facades may consult configuration while importing.
            # Keep that state and logging inside this invocation's owned tree;
            # no user home, configured secret or ambient OpenClaw state crosses
            # the credential-free reference boundary.
            source_root = Path(resources.enter_context(tempfile.TemporaryDirectory(
                prefix="memory-source-oracle-")))
            source_config = source_root / "openclaw.json"
            source_config.write_text(json.dumps({
                "logging": {"level": "silent", "consoleLevel": "silent",
                            "file": str(source_root / "native.log")},
                "session": {"maintenance": {"mode": "warn"}},
            }), encoding="utf-8")
            env.update({"OPENCLAW_STATE_DIR": str(source_root / "state"),
                        "OPENCLAW_CONFIG_PATH": str(source_config)})
            if source_policy:
                env.update({"OPENCLAW_HOME": str(source_root), "HOME": str(source_root)})
        # Native retry helpers use TS parameter properties. Node's own source
        # loader executes these with its built-in transform support; no modified
        # reference files or precompiled stand-ins are used.
        flags = ["--experimental-transform-types"] if script.resolve() == ROOT / "equivalence/oracle.mjs" else []
        process = subprocess.Popen([str(node), *flags, str(script), str(checkout)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, env=env, cwd=script.parent,
                                   start_new_session=os.name == "posix")
        stdout, stderr = process.communicate(body, timeout=timeout)
        if process.returncode != 0:
            raise HarnessError("oracle-failed", "The TypeScript oracle exited unsuccessfully; no retry was made.")
        if len(stdout.encode("utf-8")) > _MAX_OUTPUT_BYTES:
            raise HarnessError("oracle-output-limit", "The TypeScript oracle exceeded the bounded result size.")
        result = _json(stdout)
        if source_policy:
            from equivalence.model_runtime_authority import prepare_model_node_authority
            from equivalence.redaction_policy_evidence import validate_redaction_policy_source_execution

            try:
                validate_redaction_policy_source_execution(result, cases[0], node_authority=prepare_model_node_authority(node),
                    process_pid=process.pid, coordinator_pid=os.getpid(), fixture_root=source_root)
            except (OSError, ValueError):
                raise HarnessError("redaction-source-evidence-invalid",
                                   "The isolated all-source policy caller lost its actual owner, runtime or complete output evidence.") from None
            if cases[0]["id"] == CONFIGURED_IDS[0]:
                result["configuredRecording"] = {
                    **retain_configured_capture(cases[0]["id"], "source", stdout.encode("utf-8")),
                    "pid": process.pid, "ppid": os.getpid(), "fixtureRoot": str(source_root),
                    "stderrSha256": hashlib.sha256(stderr.encode("utf-8")).hexdigest()}
        if source_policy and cases[0]["id"] in {"secret-boundary-whole-utf16", "secret-boundary-chunked-utf16"}:
            from equivalence.secret_boundary_transport import retain_streams
            result["secretSourceStreams"] = retain_streams(cases[0], ROOT, stdout, stderr)
        if execution is not None:
            try:
                result = execution.collect(result, cases)
                if len(cases) == 1 and "secretBoundaryTransport" in result["releaseTrace"]:
                    from equivalence.secret_boundary_transport import retain_streams
                    directory = Path(result["runtimeDiagnostics"][0]["retainedNativeRawPath"]).parent
                    result["releaseTrace"]["secretBoundaryTransport"]["originalStreams"] = retain_streams(
                        cases[0], ROOT, stdout, stderr, directory=directory)
                if len(cases) == 1 and cases[0]["operation"] == "embed-cache-lifecycle-runtime":
                    result["releaseTrace"]["embeddingCacheTransport"]["originalProcessStreams"] = {
                        name: {"text": value, "bytes": len(value.encode("utf8")),
                               "sha256": hashlib.sha256(value.encode("utf8")).hexdigest()}
                        for name, value in (("stdout", stdout), ("stderr", stderr))}
                if len(cases) == 1 and cases[0]["operation"] == "recall-signals-runtime":
                    result["releaseTrace"]["recallSignalsTransport"]["originalProcessStreams"] = {
                        name: {"text": value, "bytes": len(value.encode("utf8")),
                               "sha256": hashlib.sha256(value.encode("utf8")).hexdigest()}
                        for name, value in (("stdout", stdout), ("stderr", stderr))}
                if len(cases) == 1 and cases[0]["operation"] == "session-reset-boundaries-runtime":
                    result["releaseTrace"]["sessionResetBoundariesTransport"]["originalProcessStreams"] = {
                        name: {"text": value, "bytes": len(value.encode("utf8")),
                               "sha256": hashlib.sha256(value.encode("utf8")).hexdigest()}
                        for name, value in (("stdout", stdout), ("stderr", stderr))}
                if len(cases) == 1 and cases[0]["operation"] == "prompt-runtime-context-runtime":
                    result["releaseTrace"]["promptRuntimeContextTransport"]["originalProcessStreams"] = {
                        name: {"text": value, "bytes": len(value.encode("utf8")),
                               "sha256": hashlib.sha256(value.encode("utf8")).hexdigest()}
                        for name, value in (("stdout", stdout), ("stderr", stderr))}
                if len(cases) == 1 and cases[0]["operation"] == "prompt-history-repair-runtime":
                    result["releaseTrace"]["promptHistoryRepairTransport"]["originalProcessStreams"] = {
                        name: {"text": value, "bytes": len(value.encode("utf8")),
                               "sha256": hashlib.sha256(value.encode("utf8")).hexdigest()}
                        for name, value in (("stdout", stdout), ("stderr", stderr))}
                first_recall_phase = len(cases) == 1 and flush_first_recall.POINT in cases[0]["covers"]
                if first_recall_phase or (len(cases) == 1 and cases[0]["operation"] == flush_plan_target.OPERATION):
                    streams = {}
                    retained = Path(result["runtimeDiagnostics"][0]["retainedNativeRawPath"]).parent
                    for name, value in (("stdout", stdout), ("stderr", stderr)):
                        content = value.encode("utf-8")
                        with (retained / (name + ".log")).open("xb") as stream:
                            stream.write(content)
                        streams[name] = {"text": value, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
                    key = "flushFirstRecallTransport" if first_recall_phase else "flushPlanTargetTransport"
                    result["releaseTrace"][key]["originalProcessStreams"] = streams
                if len(cases) == 1 and cases[0]["operation"] in WORKSPACE_FAMILIES:
                    result["releaseTrace"][report_key(cases[0]["operation"], "Transport")]["originalProcessStreams"] = {
                        name: {"text": value, "bytes": len(value.encode("utf8")), "sha256": hashlib.sha256(value.encode("utf8")).hexdigest()}
                        for name, value in (("stdout", stdout), ("stderr", stderr))}
                if len(cases) == 1 and cases[0]["operation"] in {"forget-lineage-runtime", "forget-boundaries-runtime"}:
                    transport = ("forgetBoundariesTransport" if cases[0]["operation"] == "forget-boundaries-runtime"
                                 else "forgetLineageTransport")
                    result["releaseTrace"][transport]["originalProcessStreams"] = {
                        name: {"text": value, "bytes": len(value.encode("utf8")),
                               "sha256": hashlib.sha256(value.encode("utf8")).hexdigest()}
                        for name, value in (("stdout", stdout), ("stderr", stderr))}
            except (OSError, ValueError) as error:
                detail = str(error) if isinstance(error, RuntimeOracleError) else "Invalid execution evidence."
                failure = HarnessError("runtime-evidence-invalid",
                                       "The release runtime did not provide authenticated process and worker evidence: "
                                       + detail)
                try:
                    # Reparse the original process output: a rejected validator
                    # must not turn its own mutations into purported raw output.
                    failure.rejected_evidence = execution.capture_rejected(
                        _json(stdout), cases, stdout=stdout, stderr=stderr,
                    )
                except Exception:
                    failure.rejected_evidence = {
                        "validationStatus": "rejected", "authenticationStatus": "unverified",
                        "kind": "rejected-release-runtime-diagnostics",
                        "caseIds": [case["id"] for case in cases], "captureStatus": "unavailable-or-unsafe",
                    }
                raise failure from None
    except HarnessError as error:
        if len(cases) == 1 and cases[0]["operation"] in {
                "embed-cache-lifecycle-runtime", "session-reset-boundaries-runtime", "prompt-runtime-context-runtime", "prompt-history-repair-runtime", flush_plan_target.OPERATION, *WORKSPACE_FAMILIES}:
            if error.rejected_evidence is None:
                try:
                    rejected_result = _json(stdout) if len(stdout.encode("utf8")) <= _MAX_OUTPUT_BYTES else None
                except (ValueError, UnicodeError):
                    rejected_result = None
                try:
                    if execution is None:
                        raise ValueError("The reset execution context was not created"
                                         if cases[0]["operation"] == "session-reset-boundaries-runtime"
                                         else "The prompt runtime execution context was not created"
                                         if cases[0]["operation"] == "prompt-runtime-context-runtime"
                                         else "The history repair execution context was not created"
                                         if cases[0]["operation"] == "prompt-history-repair-runtime"
                                         else "The cache execution context was not created")
                    error.rejected_evidence = execution.capture_rejected(
                        rejected_result, cases, stdout=stdout, stderr=stderr,
                    )
                except Exception:
                    error.rejected_evidence = {
                        "validationStatus": "rejected", "authenticationStatus": "unverified",
                        "kind": "rejected-release-runtime-diagnostics", "caseIds": [cases[0]["id"]],
                        "captureStatus": "unavailable-or-unsafe", "processWorkerTraces": [],
                    }

            def cache_stream(value):
                payload = value.encode("utf8")
                text = payload[:_MAX_OUTPUT_BYTES].decode("utf8", errors="ignore")
                retained = text.encode("utf8")
                return {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload),
                        "capturedBytes": len(retained), "truncated": len(retained) != len(payload), "text": text}

            error.rejected_evidence.setdefault("stdout", cache_stream(stdout))
            error.rejected_evidence.setdefault("stderr", cache_stream(stderr))
            error.rejected_evidence["processReturnCode"] = process.returncode if process is not None else None
            error.rejected_evidence["coverageCredit"] = False
        if source_policy and stdout:
            def source_stream(value):
                original = value.encode("utf-8")
                retained = original[:4 * 1024 * 1024]
                return {"sha256": hashlib.sha256(original).hexdigest(), "bytes": len(original),
                        "retainedBytes": len(retained), "truncated": len(retained) != len(original),
                        "text": retained.decode("utf-8", errors="replace")}

            error.rejected_evidence = {
                "schemaVersion": 1, "kind": "rejected-all-source-policy-diagnostics",
                "validationStatus": "rejected", "authenticationStatus": "unverified", "caseIds": [cases[0]["id"]],
                "coverageCredit": False, "stdout": source_stream(stdout), "stderr": source_stream(stderr),
            }
        raise
    except subprocess.TimeoutExpired:
        if process is not None:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            interrupted_stdout, interrupted_stderr = process.communicate()
            if len(cases) == 1 and cases[0]["operation"] in {
                    "session-reset-boundaries-runtime", "prompt-runtime-context-runtime", "prompt-history-repair-runtime", flush_plan_target.OPERATION, *WORKSPACE_FAMILIES}:
                stdout, stderr = interrupted_stdout, interrupted_stderr
        raise HarnessError("oracle-timeout", "The TypeScript oracle timed out; no retry was made.") from None
    except OSError:
        raise HarnessError("oracle-unavailable", "The TypeScript oracle could not start.") from None
    except (ValueError, UnicodeError):
        raise HarnessError("oracle-protocol", "The TypeScript oracle did not return valid bounded JSON.") from None
    finally:
        pending = sys.exc_info()[1]
        if (len(cases) == 1 and cases[0]["operation"] in {
                "session-reset-boundaries-runtime", "prompt-runtime-context-runtime", "prompt-history-repair-runtime", flush_plan_target.OPERATION, *WORKSPACE_FAMILIES}
                and isinstance(pending, HarnessError) and pending.rejected_evidence is None):
            # Abort handlers above still retain their actual failure, exit and
            # bounded raw evidence before the owned execution tree closes.
            try:
                if execution is None:
                    raise ValueError("The reset execution context was not created")
                pending.rejected_evidence = execution.capture_rejected(
                    None, cases, stdout=stdout, stderr=stderr,
                )
            except Exception:
                pending.rejected_evidence = {
                    "validationStatus": "rejected", "authenticationStatus": "unverified",
                    "kind": "rejected-release-runtime-diagnostics", "caseIds": [cases[0]["id"]],
                    "captureStatus": "unavailable-or-unsafe", "processWorkerTraces": [],
                }
            for name, value in (("stdout", stdout), ("stderr", stderr)):
                payload = value.encode("utf8")
                text = payload[:_MAX_OUTPUT_BYTES].decode("utf8", errors="ignore")
                retained = text.encode("utf8")
                pending.rejected_evidence.setdefault(name, {
                    "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload),
                    "capturedBytes": len(retained), "truncated": len(retained) != len(payload), "text": text,
                })
            pending.rejected_evidence["processReturnCode"] = process.returncode if process is not None else None
            pending.rejected_evidence["coverageCredit"] = False
        resources.close()
    if not isinstance(result, dict) or not isinstance(result.get("results"), list):
        raise HarnessError("oracle-protocol", "The TypeScript oracle returned an invalid result envelope.")
    rows = result["results"]
    expected = {case["id"] for case in cases}
    seen: set[str] = set()
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or row["id"] not in expected or row["id"] in seen
                or type(row.get("ok")) is not bool
                or set(row) != ({"id", "ok", "result"} if row["ok"] else {"id", "ok", "error"})):
            raise HarnessError("oracle-protocol", "The TypeScript oracle returned duplicate or invalid case identities.")
        seen.add(row["id"])
    if seen != expected:
        raise HarnessError("oracle-protocol", "The TypeScript oracle omitted registered cases.")
    if release_runtime is not None:
        if (result.get("kind") != "official-release-runtime-comparison" or result.get("sources") != []
                or not result.get("releaseSources")):
            raise HarnessError("runtime-evidence-invalid", "Compiled release evidence must remain separate from Git sources.")
        return result
    sources = result.get("sources", [])
    if not isinstance(sources, list) or not sources:
        raise HarnessError("oracle-protocol", "The TypeScript oracle returned invalid source evidence.")
    seen_sources: set[str] = set()
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get("path"), str):
            raise HarnessError("oracle-protocol", "The TypeScript oracle returned invalid source evidence.")
        path = (checkout / source["path"]).resolve()
        expected_hash = source.get("sha256")
        if (Path(source["path"]).is_absolute() or ".." in Path(source["path"]).parts
                or Path(source["path"]).as_posix() != source["path"]
                or not path.is_relative_to(checkout.resolve()) or source["path"] in seen_sources
                or not isinstance(expected_hash, str) or not _SHA256.fullmatch(expected_hash)
                or not path.is_file() or _digest(path) != expected_hash
                or _committed_digest(checkout, source["path"]) != expected_hash):
            raise HarnessError("oracle-source-mismatch", "Oracle source evidence does not match the reference checkout.")
        seen_sources.add(source["path"])
    if not any(Path(path).suffix in {".ts", ".mts", ".cts"} for path in seen_sources):
        raise HarnessError("oracle-source-mismatch", "The oracle did not identify any committed TypeScript source.")
    return result


def _same_json(left: Any, right: Any) -> bool:
    # bool is a subclass of int in Python; JSON booleans must not pass as 1/0.
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same_json(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_same_json(a, b) for a, b in zip(left, right))
    return left == right


def _host_restart_session_family_complete(rows: list[dict]) -> bool:
    """Neither restart point is credited without every exact, validated match."""
    from equivalence.host_restart_session import CASE_HASHES, OPERATION, POINTS, validate_registration

    family = [row for row in rows if row.get("operation") == OPERATION
              or set(row.get("covers", ())) & set(POINTS)]
    if (len(family) != len(CASE_HASHES) or {row.get("id") for row in family} != set(CASE_HASHES)
            or any(row.get("status") != "matched" or row.get("runtimeEvidenceValidated") is not True for row in family)):
        return False
    try:
        validate_registration([{key: row[key] for key in ("id", "operation", "requirement", "covers", "input")}
                               for row in family])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _host_update_isolation_family_complete(rows: list[dict]) -> bool:
    """Neither update point is credited without every exact, validated match."""
    from equivalence.host_update_isolation import CASE_HASHES, OPERATION, POINTS, validate_registration

    family = [row for row in rows if row.get("operation") == OPERATION
              or set(row.get("covers", ())) & set(POINTS)]
    if (len(family) != len(CASE_HASHES) or {row.get("id") for row in family} != set(CASE_HASHES)
            or any(row.get("status") != "matched" or row.get("runtimeEvidenceValidated") is not True for row in family)):
        return False
    try:
        validate_registration([{key: row[key] for key in ("id", "operation", "requirement", "covers", "input")}
                               for row in family])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _validate_host_turn_barrier_v4_registration(cases: list[dict]) -> None:
    from equivalence.host_turn_barrier_v4 import OPERATION, POINTS, build_cases, registered_case
    from equivalence.host_turn_barrier_boundaries import OPERATION as boundary_operation

    family = [case for case in cases if case.get("operation") == OPERATION
              or case.get("requirement") == "host.turn-barrier" and case.get("operation") != boundary_operation
              or set(case.get("covers", ())) & set(POINTS)]
    if not family:
        return
    expected = [registered_case(case) for case in build_cases()]
    if len(family) != 4 or {case.get("id") for case in family} != {case["id"] for case in expected}:
        raise ValueError("Host V4 outcomes require all four exact registered wrappers atomically")
    approved = {case["id"]: case for case in expected}
    if any(not _same_json(case, approved[case["id"]]) for case in family):
        raise ValueError("Host V4 registration changed its whole frozen wrapper or original point membership")


def _host_turn_barrier_family_complete(rows: list[dict]) -> bool:
    """The natural follow-up outcome is not credited without every exact, validated match."""
    if any(row.get("operation") == "host-turn-barrier-v4-runtime" for row in rows):
        from equivalence.host_turn_barrier_v4 import CASE_HASHES, OPERATION, POINTS
        REQUIREMENT = "host.turn-barrier"
        validate_registration = _validate_host_turn_barrier_v4_registration
    else:
        from equivalence.host_turn_barrier import CASE_HASHES, OPERATION, POINTS, REQUIREMENT, validate_registration
    from equivalence.host_turn_barrier_boundaries import OPERATION as boundary_operation

    family = [row for row in rows if row.get("operation") == OPERATION
              or row.get("requirement") == REQUIREMENT and row.get("operation") != boundary_operation
              or set(row.get("covers", ())) & set(POINTS)]
    if (len(family) != len(CASE_HASHES) or {row.get("id") for row in family} != set(CASE_HASHES)
            or any(row.get("status") != "matched" or row.get("runtimeEvidenceValidated") is not True for row in family)):
        return False
    try:
        validate_registration([{key: row[key] for key in ("id", "operation", "requirement", "covers", "input")}
                               for row in family])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _host_turn_barrier_boundaries_family_complete(rows: list[dict]) -> bool:
    """The boundary point needs all six exact, matched, affirmatively validated members."""
    from equivalence.host_turn_barrier import OPERATION as legacy_outcome_operation
    from equivalence.host_turn_barrier_v4 import OPERATION as current_outcome_operation
    from equivalence.host_turn_barrier_boundaries import CASE_HASHES, OPERATION, POINTS, REQUIREMENT, validate_registration

    outcome_operations = {legacy_outcome_operation, current_outcome_operation}
    family = [row for row in rows if row.get("operation") == OPERATION
              or row.get("requirement") == REQUIREMENT and row.get("operation") not in outcome_operations
              or str(row.get("id", "")).startswith("host-turn-barrier-boundaries-")
              or set(row.get("covers", ())) & set(POINTS)]
    if (len(family) != len(CASE_HASHES) or {row.get("id") for row in family} != set(CASE_HASHES)
            or any(row.get("status") != "matched" or row.get("runtimeEvidenceValidated") is not True for row in family)):
        return False
    try:
        validate_registration([{key: row[key] for key in ("id", "operation", "requirement", "covers", "input")}
                               for row in family])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _index_identity_boundaries_family_complete(rows: list[dict]) -> bool:
    """Only the complete exact family with affirmative custody can verify this original point."""
    from equivalence.index_identity_boundaries import CASE_HASHES, family_members, validate_registration

    family = family_members(rows)
    if (len(family) != len(CASE_HASHES)
            or any(row.get("status") != "matched" or row.get("runtimeEvidenceValidated") is not True
                   for row in family)):
        return False
    try:
        validate_registration([{key: row[key] for key in ("id", "operation", "requirement", "covers", "input")}
                               for row in family])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _query_sync_outcomes_family_complete(rows: list[dict]) -> bool:
    """Only the complete exact family with affirmative custody can verify this original point."""
    from equivalence.query_sync_outcomes import CASE_HASHES, family_members, validate_registration

    family = family_members(rows)
    if (len(family) != len(CASE_HASHES)
            or any(row.get("status") != "matched" or row.get("runtimeEvidenceValidated") is not True
                   for row in family)):
        return False
    try:
        validate_registration([{key: row[key] for key in ("id", "operation", "requirement", "covers", "input")}
                               for row in family])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _query_sync_boundaries_family_complete(rows: list[dict]) -> bool:
    """Only the complete exact family with affirmative custody can verify this original point."""
    from equivalence.query_sync_boundaries import CASE_HASHES, family_members, validate_registration

    family = family_members(rows)
    if (len(family) != len(CASE_HASHES)
            or any(row.get("status") != "matched" or row.get("runtimeEvidenceValidated") is not True
                   for row in family)):
        return False
    try:
        validate_registration([{key: row[key] for key in ("id", "operation", "requirement", "covers", "input")}
                               for row in family])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _forget_index_fence_family_complete(rows: list[dict]) -> bool:
    """Both original points require every exact member and affirmative paired custody."""
    from equivalence.forget_index_fence_v6 import CASE_HASHES, family_members, validate_registration

    family = family_members(rows)
    if (len(family) != len(CASE_HASHES)
            or any(row.get("status") != "matched" or row.get("runtimeEvidenceValidated") is not True
                   for row in family)):
        return False
    try:
        validate_registration([{key: row[key] for key in ("id", "operation", "requirement", "covers", "input")}
                               for row in family])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _forget_index_fence_raw_file(directory: Path, side: str) -> tuple[Path, Any]:
    """Select only the actual owned V6 transport file, without following aliases."""
    names = {"native": "evidence/native-raw.json", "python": "python-raw.json"}
    if side not in names:
        raise ValueError("Unknown forget/index-fence capture side")
    directory = Path(directory)
    root = ROOT / ".equivalence-results" / "forget-index-fence-v6"
    if (not directory.is_absolute() or ".." in directory.parts
            or directory.resolve(strict=True) != directory
            or root.resolve(strict=True) != root
            or not directory.is_relative_to(root) or not directory.is_dir()):
        raise ValueError("Forget/index-fence capture escaped its actual owned harness directory")
    path = directory / names[side]
    if path.resolve(strict=True) != path:
        raise ValueError("Forget/index-fence capture path is aliased")
    info = path.lstat()
    if side == "native":
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 128 * 1024 * 1024:
            raise ValueError("Invalid original forget/index-fence diagnostic file")
    else:
        _validate_python_runtime_diagnostic_file(info, "forget-index-fence-v6-runtime")
    return path, info


def _forget_index_fence_file_identity(info: Any) -> tuple:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _forget_index_fence_raw_receipt(directory: Path, side: str, *, load: bool) -> tuple[dict, bytes | None]:
    path, before = _forget_index_fence_raw_file(directory, side)
    digest, size, payload = hashlib.sha256(), 0, None
    with path.open("rb") as stream:
        if _forget_index_fence_file_identity(os.fstat(stream.fileno())) != _forget_index_fence_file_identity(before):
            raise ValueError("Forget/index-fence capture changed before its original file was opened")
        if load:
            payload = stream.read(before.st_size + 1)
            digest.update(payload)
            size = len(payload)
        else:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
                if size > before.st_size:
                    raise ValueError("Forget/index-fence capture grew during its byte seal")
        after = os.fstat(stream.fileno())
    current_path, current = _forget_index_fence_raw_file(directory, side)
    if (current_path != path or size != before.st_size
            or _forget_index_fence_file_identity(before) != _forget_index_fence_file_identity(after)
            or _forget_index_fence_file_identity(before) != _forget_index_fence_file_identity(current)):
        raise ValueError("Forget/index-fence capture changed during its byte seal")
    return {"directory": str(directory), "file": path.relative_to(directory).as_posix(),
            "bytes": size, "sha256": digest.hexdigest()}, payload


def _read_forget_index_fence_raw(directory: Path, side: str) -> tuple[dict, list]:
    """Read one complete JSON capture; never truncate or deduplicate its source bytes."""
    reference, payload = _forget_index_fence_raw_receipt(directory, side, load=True)

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Forget/index-fence capture contains a duplicate JSON key")
            result[key] = value
        return result

    def invalid_constant(_):
        raise ValueError("Forget/index-fence capture contains a non-finite JSON constant")

    snapshots = json.loads(payload.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid_constant)
    if not isinstance(snapshots, list) or len(snapshots) != 1 or not isinstance(snapshots[0], dict):
        raise ValueError("Forget/index-fence requires exactly one whole raw capture record")
    return reference, snapshots


def _forget_index_fence_reference_directory(reference: dict, side: str, directory: Path) -> Path:
    expected_file = {"native": "evidence/native-raw.json", "python": "python-raw.json"}.get(side)
    if (not isinstance(reference, dict) or set(reference) != {"directory", "file", "bytes", "sha256"}
            or not isinstance(reference.get("directory"), str)
            or reference["directory"] != str(directory)
            or str(Path(reference["directory"])) != reference["directory"]
            or reference.get("file") != expected_file or expected_file is None
            or type(reference.get("bytes")) is not int or reference["bytes"] <= 0
            or not isinstance(reference.get("sha256"), str) or not _SHA256.fullmatch(reference["sha256"])):
        raise ValueError("Invalid forget/index-fence raw snapshot reference")
    return Path(reference["directory"])


def _load_forget_index_fence_reference(reference: dict, side: str, directory: Path) -> list:
    directory = _forget_index_fence_reference_directory(reference, side, directory)
    actual, snapshots = _read_forget_index_fence_raw(directory, side)
    if actual != reference:
        raise ValueError("Forget/index-fence raw snapshot reference differs from the complete original file")
    return snapshots


def _seal_forget_index_fence_references(report: dict, expected_references: dict) -> None:
    """Rehash every V6 capture before credit; earlier families retain their inline format."""
    rows = {row["id"]: row for row in report["cases"]
            if row.get("operation") == "forget-index-fence-v6-runtime"}
    for identifier, row in rows.items():
        try:
            diagnostics = [item for item in report["runtimeDiagnostics"] if item.get("id") == identifier]
            sides = [item.get("side") for item in diagnostics]
            if len(set(sides)) != len(sides) or any(side not in {"native", "python"} for side in sides):
                raise ValueError("A forget/index-fence capture side was duplicated or changed")
            if {(identifier, side) for side in sides} != {
                    key for key in expected_references if key[0] == identifier}:
                raise ValueError("A selected forget/index-fence original capture reference was omitted")
            for item in diagnostics:
                reference = item["rawSnapshotReference"]
                expected = expected_references[identifier, item["side"]]
                if reference != expected or item["evidenceDirectory"] != expected["directory"]:
                    raise ValueError("A selected forget/index-fence capture locator was replaced after authentication")
                directory = _forget_index_fence_reference_directory(
                    reference, item["side"], Path(item["evidenceDirectory"]))
                actual, _ = _forget_index_fence_raw_receipt(directory, item["side"], load=False)
                if actual != reference or item["sha256"] != reference["sha256"] or "rawSnapshots" in item:
                    raise ValueError("A forget/index-fence raw snapshot reference changed after custody validation")
            if row.get("runtimeEvidenceValidated") is True and (
                    set(sides) != {"native", "python"}
                    or any(item.get("validationStatus") != "verified" for item in diagnostics)):
                raise ValueError("Paired forget/index-fence credit lacks both verified original file references")
        except (KeyError, TypeError, OSError, ValueError, RuntimeError) as error:
            row.update(status="blocked", code="forget-index-fence-evidence-changed", runtimeEvidenceValidated=False)
            raise HarnessError("runtime-evidence-changed", "Referenced forget/index-fence raw custody changed before the final seal.") from error


def _seal_host_v4_references(report: dict, expected: dict) -> None:
    """Keep each migrated Host's whole inline view bound to its retained original file."""
    root = ROOT / ".equivalence-results/host-turn-barrier-v4"
    for row in report["cases"]:
        if row.get("operation") != "host-turn-barrier-v4-runtime":
            continue
        try:
            entries = [item for item in report["runtimeDiagnostics"] if item.get("id") == row["id"]]
            sides = [item.get("side") for item in entries]
            if len(set(sides)) != len(sides) or any(side not in {"native", "python"} for side in sides):
                raise ValueError("Host V4 duplicated or changed an original capture side")
            if {(row["id"], side) for side in sides} != {key for key in expected if key[0] == row["id"]}:
                raise ValueError("Host V4 omitted a selected retained original file")
            for item in entries:
                retained = expected[row["id"], item["side"]]
                if {key: item[key] for key in ("evidenceDirectory", "sha256")} != retained:
                    raise ValueError("Host V4 changed its authenticated original locator")
                directory = Path(item["evidenceDirectory"])
                filename = "evidence/native-raw.json" if item["side"] == "native" else "python-raw.json"
                path = directory / filename
                if (not directory.is_absolute() or ".." in directory.parts or not directory.is_relative_to(root)
                        or directory.resolve(strict=True) != directory or path.resolve(strict=True) != path
                        or root.resolve(strict=True) != root):
                    raise ValueError("Host V4 escaped its owned physical capture root")
                before = path.lstat()
                maximum = (32 if item["side"] == "native" else 16) * 1024 * 1024
                if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > maximum:
                    raise ValueError("Host V4 original file changed ownership or exceeded its unchanged raw bound")
                with path.open("rb") as stream:
                    if _forget_index_fence_file_identity(os.fstat(stream.fileno())) != _forget_index_fence_file_identity(before):
                        raise ValueError("Host V4 original file changed before open")
                    data = stream.read(before.st_size + 1)
                    after = os.fstat(stream.fileno())
                if (len(data) != before.st_size
                        or _forget_index_fence_file_identity(after) != _forget_index_fence_file_identity(before)
                        or _forget_index_fence_file_identity(path.lstat()) != _forget_index_fence_file_identity(before)
                        or hashlib.sha256(data).hexdigest() != item["sha256"]
                        or not _same_json(_json(data.decode("utf-8")), item["rawSnapshots"])):
                    raise ValueError("Host V4 whole original file or inline capture changed after custody validation")
            if row.get("runtimeEvidenceValidated") is True and (
                    set(sides) != {"native", "python"} or any(item["validationStatus"] != "verified" for item in entries)):
                raise ValueError("Host V4 paired credit lacks both affirmatively verified original files")
        except (KeyError, TypeError, OSError, ValueError, RuntimeError) as error:
            row.update(status="blocked", runtimeEvidenceValidated=False, code="host-turn-barrier-v4-evidence-changed")
            raise HarnessError("runtime-evidence-changed", "Retained Host V4 original custody changed before the final seal.") from error


def _validate_forget_index_fence_pair(case: dict, original: dict, snapshots: list,
                                    native_result: dict, sdk_result: dict, *, node: Path,
                                    checkout: Path, sdk_directory: Path) -> None:
    """Bind both actual physical directories and independently selected source roots."""
    from equivalence.forget_index_fence_evidence import validate_pair

    if (original.get("validationStatus") != "verified"
            or not isinstance(original.get("rawSnapshotReference"), dict) or len(snapshots) != 1
            or not isinstance(original.get("evidenceDirectory"), str)):
        raise ValueError("Forget/index-fence requires one authenticated original and SDK capture")
    native_snapshots = _load_forget_index_fence_reference(
        original["rawSnapshotReference"], "native", Path(original["evidenceDirectory"]))
    if validate_pair(
            case, native_snapshots[0], snapshots[0], native_result, sdk_result,
            approved_node=node, approved_reference=checkout, approved_sdk_root=ROOT, approved_adapter_root=ROOT,
            native_directory=Path(original["evidenceDirectory"]), sdk_directory=sdk_directory) is not True:
        raise ValueError("Forget/index-fence custody did not affirmatively validate")


def _seal_forget_index_fence_authorities(report: dict, *, checkout: Path,
                                         node: Path, runtime_root: Path) -> None:
    """Recheck independently chosen Native authorities after both engine phases."""
    from equivalence.forget_index_fence_bindings import prepare_forget_index_fence_bindings
    from equivalence.model_runtime_authority import prepare_model_node_authority

    try:
        if (prepare_forget_index_fence_bindings(checkout, runtime_root) != report["forgetIndexFenceBindings"]
                or prepare_model_node_authority(node) != report["forgetIndexFenceNode"]):
            raise ValueError("The independently selected original authority changed")
    except (KeyError, TypeError, OSError, ValueError, RuntimeError) as error:
        for row in report["cases"]:
            if row.get("operation") == "forget-index-fence-v6-runtime":
                row.update(status="blocked", code="forget-index-fence-authority-changed", runtimeEvidenceValidated=False)
        raise HarnessError("runtime-evidence-changed", "Original forget/index-fence source/artifact/executable owners changed before the final seal.") from error


def _validate_python_runtime_diagnostic_file(info: Any, operation: str) -> None:
    """Bound complete SDK custody without truncating or deduplicating its bytes."""
    limit_mib = (512 if operation in {"forget-index-fence-runtime", "forget-index-fence-v2-runtime", "forget-index-fence-v3-runtime", "forget-index-fence-v4-runtime", "forget-index-fence-v5-runtime", "forget-index-fence-v6-runtime"} else
                 32 if operation == "host-turn-barrier-boundaries-runtime" else 16)
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_size > limit_mib * 1024 * 1024):
        raise ValueError("Invalid runtime diagnostic file.")


def _retain_failed_sdk_capture(report: dict, case: dict, directory: Path | None) -> None:
    """Attach the new SDK's eager failure record without authenticating it."""
    families = {flush_plan_target.OPERATION: "flush-plan-target", "prompt-history-repair-runtime": "prompt-history-repair", **{op: evidence_family(op) for op in WORKSPACE_FAMILIES}}
    if case.get("operation") not in families or any(
            item.get("side") == "python" and item.get("id") == case["id"]
            for item in report["runtimeDiagnostics"]):
        return
    record = {"id": case["id"], "side": "python", "evidenceDirectory": str(directory),
              "validationStatus": "unverified", "authenticationStatus": "unverified", "coverageCredit": False}
    try:
        parent = ROOT / ".equivalence-results" / families[case["operation"]]
        if (directory is None or directory.resolve(strict=True) != directory or not directory.is_relative_to(parent)
                or not directory.is_dir()):
            raise ValueError("History SDK diagnostics escaped their retained owner")
        evidence = directory / "python-raw.json"
        info = evidence.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16 * 1024 * 1024:
            raise ValueError("History SDK diagnostics exceeded their original bound")
        raw = evidence.read_bytes()
        record.update(sha256=hashlib.sha256(raw).hexdigest(), rawSnapshots=_json(raw.decode("utf8")),
                      retainedSdkRawPath=str(evidence), sdkRawBytes=len(raw))
    except (OSError, ValueError, UnicodeError):
        record["captureStatus"] = "unavailable-or-unsafe"
    report["runtimeDiagnostics"].append(record)


def _retain_failed_host_update_capture(report: dict, case: dict, directory: Path | None) -> None:
    """Keep the SDK host's own streams when it failed before any capture was admitted.

    The coordinator writes its complete record even when a host child fails. It is
    attached as rejected evidence: it earns nothing and is never used for comparison.
    """
    if directory is None or any(item.get("side") == "python" and item.get("id") == case["id"]
                                for item in report["runtimeDiagnostics"]):
        return
    evidence = directory / "python-raw.json"
    try:
        info = evidence.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16 * 1024 * 1024:
            return
        raw = evidence.read_bytes()
        snapshots = _json(raw.decode("utf-8"))
    except (OSError, ValueError):
        return
    report["runtimeDiagnostics"].append({"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                         "rawSnapshots": snapshots, "validationStatus": "rejected"})


def _retain_failed_host_turn_barrier_capture(report: dict, case: dict, directory: Path | None) -> None:
    """Keep the SDK host's own streams when it failed before any capture was admitted.

    The coordinator writes its complete record even when a host child fails. It is
    attached as rejected evidence: it earns nothing and is never used for comparison.
    """
    if directory is None or any(item.get("side") == "python" and item.get("id") == case["id"]
                                for item in report["runtimeDiagnostics"]):
        return
    evidence = directory / "python-raw.json"
    try:
        info = evidence.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 32 * 1024 * 1024:
            return
        raw = evidence.read_bytes()
        snapshots = _json(raw.decode("utf-8"))
    except (OSError, ValueError):
        return
    report["runtimeDiagnostics"].append({"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                         "rawSnapshots": snapshots, "validationStatus": "rejected"})


def run_suite(*, checkout: Path, node: Path, smoke: bool = False,
              reference_path: Path = ROOT / "equivalence/reference.json",
              scope_path: Path = ROOT / "equivalence/scope.json",
              oracle_path: Path = ROOT / "equivalence/oracle.mjs",
              cases: list[dict] | None = None,
              python_runner: Callable[[dict], Any] | None = None,
              dependency_root: Path = ROOT / ".reference/npm",
              release_runtime_root: Path = ROOT / ".reference/release-runtime",
              timeout_seconds: float = 30) -> tuple[dict, int]:
    """Return the report and exit code 0(pass), 1(incomplete/diff), 2(blocked)."""
    started = time.monotonic()
    report: dict[str, Any] = {
        "schemaVersion": 1, "kind": "pinned-differential-acceptance",
        "mode": "smoke" if smoke else "full", "startedAt": datetime.now(timezone.utc).isoformat(),
        "claim": "Registered cases only; no full-equivalence claim." if smoke else
                 "All declared acceptance points are required; historical match labels are not evidence.",
        "environment": {"pythonVersion": platform.python_version(), "platform": sys.platform},
        "status": "blocked", "cases": [], "requirements": [], "errors": [],
        "providerMode": "model-free local fixtures", "providerCredentialsForwarded": False,
        "paidProviderCalls": 0,
    }
    resources = ExitStack()
    forget_reference_seals = {}
    host_v4_reference_seals = {}
    try:
        target, scope = _load(reference_path), _load(scope_path)
        if not isinstance(target, dict):
            raise HarnessError("reference-contract-invalid", "A versioned reference contract is required.")
        default_smoke = smoke and cases is None
        if cases is None or python_runner is None:
            from equivalence.cases import build_cases, run_python
            cases = build_cases() if cases is None else cases
            python_runner = run_python if python_runner is None else python_runner
        requirements, _ = _validate_scope(scope, cases)
        from equivalence.catalog_migration import REGISTERED_CASES, definition_authority

        if not smoke and len(cases) == REGISTERED_CASES:
            report["definitionMigration"] = definition_authority(cases, fif_version="v6")
        if default_smoke:
            cases = [case for case in cases if case["operation"] not in
                     (heartbeat_scratch_acceptance.OPERATION, interrupted_turns.OPERATION)]
        scratch_cases = [case for case in cases if case["operation"] == heartbeat_scratch_acceptance.OPERATION]
        interrupted_cases = [case for case in cases if case["operation"] == interrupted_turns.OPERATION]
        runtime_operations = {
            "index-lifecycle-runtime", "flush-trigger-runtime", "flush-execution-runtime",
            "exact-path-runtime",
            "importance-project-runtime",
            "search-contract-runtime", "search-contract-helper-runtime",
            "get-contract-runtime", "get-contract-helper-runtime",
            "deadline-partial-runtime",
            "deadline-partial-get-runtime",
            "session-contract-runtime", "session-contract-helper-runtime",
            "transcript-boundary-runtime", "durable-session-runtime",
            "turn-trust-runtime",
            "workspace-isolation-runtime",
            "model-session-runtime", "model-tool-result-runtime", "trust-worker-runtime", "model-tool-error-runtime",
            "entry-memory-publication-runtime", "entry-session-publication-runtime", "entry-provider-preparation-runtime",
            "atomic-commit-runtime", "atomic-append-runtime", "atomic-bootstrap-runtime",
            "bootstrap-discovery-runtime",
            "memory-budget-runtime", "memory-budget-apply-runtime",
            "workspace-lock-process-runtime",
            "promotion-ranking-runtime", "promotion-apply-reconcile-runtime", "promotion-apply-family-runtime", "deep-consolidation-runtime",
            "host-restart-session-runtime",
            "host-update-isolation-runtime",
            "host-turn-barrier-runtime",
            "host-turn-barrier-v4-runtime",
            "host-turn-barrier-boundaries-runtime",
            "index-identity-boundaries-runtime",
            "query-sync-outcomes-runtime",
            "query-sync-boundaries-runtime",
            "forget-index-fence-v6-runtime",
            "forget-lineage-runtime",
            "forget-boundaries-runtime",
            "recall-signals-runtime",
            "session-reset-boundaries-runtime",
            "prompt-runtime-context-runtime",
            "prompt-history-repair-runtime",
            flush_plan_target.OPERATION, *WORKSPACE_FAMILIES,
            "embed-cache-lifecycle-runtime", "automation-job-state-runtime", "automation-job-outcomes-runtime",
            "compaction-assembly-restart-runtime",
            "heartbeat-turn-outcomes-runtime", "provider-overflow-host-runtime",
        }
        runtime_cases = [case for case in cases if case["operation"] in runtime_operations]
        source_cases = [case for case in cases if case["operation"] not in runtime_operations
                        and case["operation"] not in (heartbeat_scratch_acceptance.OPERATION, interrupted_turns.OPERATION)]
        policy_source_cases = [case for case in source_cases if case["operation"] == "redaction-policy-source"]
        ordinary_source_cases = [case for case in source_cases if case["operation"] != "redaction-policy-source"]
        report["manifestSha256"] = {"reference": _digest(reference_path), "scope": _digest(scope_path)}
        source_map = ROOT / "equivalence/source-map.json"
        if (reference_path.resolve() == ROOT / "equivalence/reference.json"
                and scope_path.resolve() == ROOT / "equivalence/scope.json" and source_map.is_file()):
            # Inventory identity is traceability metadata, never case coverage.
            report["manifestSha256"]["sourceMap"] = _digest(source_map)
        report["reference"] = _validate_reference(checkout, node, target)
        report["implementation"] = _implementation_identity()
        report["oracleSha256"] = _digest(oracle_path) if oracle_path.is_file() else None
        case_module = ROOT / "equivalence/cases.py"
        report["casesSha256"] = _digest(case_module) if case_module.is_file() else None
        dependencies = bindings = None
        required_artifact_execution = any(case["operation"] in {
            "storage-discovery", "storage-read-paths", "index-identity",
            "embedding-cache", "incremental-index",
            "index-publication",
        } for case in cases)
        reuse_operations = frozenset(case["operation"] for case in cases
                                     if case["operation"] in {
                                         "bootstrap-budget", "flush-contract", "flush-target", "engine-numeric-boundaries", "engine-unicode-collation", "session-projection",
                                         "vector-scoring", "hybrid-scoring", "exact-path-priority",
                                         "importance-project",
                                         "search-contract",
                                         "get-contract",
                                         "deadline-partial",
                                         "session-contract",
                                     })
        native_storage = required_artifact_execution or bool(reuse_operations)
        cache_bindings = any(case["operation"] == "embedding-cache" for case in cases)
        publication_bindings = any(case["operation"] == "index-publication" for case in cases)
        if native_storage or policy_source_cases:
            from equivalence.dependencies import prepare_dependencies

            try:
                dependencies = prepare_dependencies(checkout, dependency_root)
                if native_storage:
                    bindings = _reference_bindings(checkout, cache=cache_bindings,
                                                   publication=publication_bindings,
                                                   reuse_operations=reuse_operations)
            except (OSError, ValueError, RuntimeError):
                raise HarnessError("reference-dependencies-unavailable",
                                   "Verified native dependencies and binding provenance are required; "
                                   "prepare them with python -m equivalence.dependencies --install.") from None
        adapter_hashes = _adapter_identity()
        report["adapterSha256"] = adapter_hashes
        oracle = (_oracle(node, oracle_path, checkout, ordinary_source_cases, timeout_seconds,
                          dependencies=dependencies, bindings=bindings)
                  if ordinary_source_cases else {"results": [], "sources": [], "dependencySources": []})
        if policy_source_cases:
            from equivalence.model_runtime_authority import prepare_model_node_authority
            from equivalence.redaction_policy_evidence import prepare_redaction_policy_source_bindings

            report["redactionPolicySourceBindings"] = prepare_redaction_policy_source_bindings(checkout)
            report["modelNodeAuthority"] = prepare_model_node_authority(node)
            report["sourcePolicyDiagnostics"] = []
            source_members = {entry["path"]: entry for entry in oracle["sources"]}
            dependency_members = {(entry["package"], entry["path"]): entry for entry in oracle.get("dependencySources", [])}
            for case in policy_source_cases:
                try:
                    native = _oracle(node, oracle_path, checkout, [case], timeout_seconds, dependencies=dependencies)
                except HarnessError:
                    report["failedReferenceCaseId"] = case["id"]
                    raise
                oracle["results"].extend(native["results"])
                receipt = {"id": case["id"], "sourceExecution": native["sourceExecution"]}
                if "secretSourceStreams" in native:
                    receipt["originalStreams"] = native["secretSourceStreams"]
                if "configuredRecording" in native:
                    receipt["configuredRecording"] = native["configuredRecording"]
                report["sourcePolicyDiagnostics"].append(receipt)
                for entry in native["sources"]:
                    if entry["path"] in source_members and source_members[entry["path"]] != entry:
                        raise HarnessError("source-changed", "An isolated source owner changed between cases.")
                    source_members[entry["path"]] = entry
                for entry in native.get("dependencySources", []):
                    key = (entry["package"], entry["path"])
                    if key in dependency_members and dependency_members[key] != entry:
                        raise HarnessError("dependency-changed", "An isolated source dependency changed between cases.")
                    dependency_members[key] = entry
            oracle["sources"] = [source_members[key] for key in sorted(source_members)]
            oracle["dependencySources"] = [dependency_members[key] for key in sorted(dependency_members)]
        report["runtimeDiagnostics"] = []
        runtime_config = None
        if runtime_cases:
            from equivalence.release_runtime import prepare_release_runtime

            try:
                runtime_config = prepare_release_runtime(checkout, release_runtime_root)
            except (OSError, ValueError, RuntimeError):
                raise HarnessError("release-runtime-unavailable",
                                   "Authenticated official release artifacts are required; prepare them with "
                                   "python -m equivalence.release_runtime --install.") from None
            report["releaseRuntime"] = {key: value for key, value in runtime_config.items()
                                        if key not in {"runtimeRoot", "packages"}}
            report["releaseRuntime"]["packages"] = [
                {key: value for key, value in package.items() if key not in {"directory", "files"}}
                for package in runtime_config["packages"]
            ]
            flush_runtime = any(case["operation"] == "flush-trigger-runtime" for case in runtime_cases)
            if flush_runtime:
                from equivalence.flush_runtime_bindings import prepare_flush_runtime_bindings

                try:
                    report["flushRuntimeBindings"] = prepare_flush_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("flush-runtime-owner-unavailable",
                                       "The reviewed native flush owner/export could not be verified.") from None
            flush_plan = any(case["operation"] == flush_plan_target.OPERATION for case in runtime_cases)
            if flush_plan:
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["flushPlanTargetNode"] = prepare_model_node_authority(node)
            flush_execution = flush_plan or any(case["operation"] == "flush-execution-runtime" for case in runtime_cases)
            if flush_execution:
                from equivalence.flush_execution_bindings import prepare_flush_execution_bindings

                try:
                    report["flushExecutionBindings"] = prepare_flush_execution_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("flush-execution-owner-unavailable",
                                       "The reviewed native flush execution owners could not be verified.") from None
            exact_path_runtime = any(case["operation"] == "exact-path-runtime" for case in runtime_cases)
            if exact_path_runtime:
                from equivalence.exact_path_runtime_bindings import prepare_exact_path_runtime_bindings

                try:
                    report["exactPathRuntimeBindings"] = prepare_exact_path_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("exact-path-runtime-owner-unavailable",
                                       "The reviewed native keyword priority owners could not be verified.") from None
            importance_project_runtime = any(
                case["operation"] == "importance-project-runtime" for case in runtime_cases
            )
            if importance_project_runtime:
                from equivalence.importance_project_runtime_bindings import (
                    prepare_importance_project_runtime_bindings,
                )

                try:
                    report["importanceProjectRuntimeBindings"] = prepare_importance_project_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("importance-project-runtime-owner-unavailable",
                                       "The reviewed native stored-ranking owners could not be verified.") from None
            search_contract_runtime = any(case["operation"] in {
                "search-contract-runtime", "search-contract-helper-runtime",
            } for case in runtime_cases)
            if search_contract_runtime:
                from equivalence.search_contract_runtime_bindings import prepare_search_contract_runtime_bindings

                try:
                    report["searchContractRuntimeBindings"] = prepare_search_contract_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("search-contract-runtime-owner-unavailable",
                                       "The reviewed native search-tool owners could not be verified.") from None
            get_contract_runtime = any(case["operation"] in {
                "get-contract-runtime", "get-contract-helper-runtime",
            } for case in runtime_cases)
            if get_contract_runtime:
                from equivalence.get_contract_runtime_bindings import prepare_get_contract_runtime_bindings

                try:
                    report["getContractRuntimeBindings"] = prepare_get_contract_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("get-contract-runtime-owner-unavailable",
                                       "The reviewed native get-tool owners could not be verified.") from None
            deadline_partial_runtime = any(case["operation"] in {
                "deadline-partial-runtime", "deadline-partial-get-runtime",
            } for case in runtime_cases)
            if deadline_partial_runtime:
                from equivalence.deadline_partial_runtime_bindings import prepare_deadline_partial_runtime_bindings

                try:
                    report["deadlinePartialRuntimeBindings"] = prepare_deadline_partial_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("deadline-partial-runtime-owner-unavailable",
                                       "The reviewed native deadline/corpus owners could not be verified.") from None
            session_contract_runtime = any(case["operation"] in {
                "session-contract-runtime", "session-contract-helper-runtime",
            } for case in runtime_cases)
            if session_contract_runtime:
                from equivalence.session_admission_runtime_bindings import prepare_session_admission_runtime_bindings

                try:
                    report["sessionAdmissionRuntimeBindings"] = prepare_session_admission_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("session-contract-runtime-owner-unavailable",
                                       "The reviewed native session admission/visibility owners could not be verified.") from None
            if any(case["operation"] == "workspace-isolation-runtime" for case in runtime_cases):
                from equivalence.workspace_isolation_runtime_bindings import prepare_workspace_isolation_runtime_bindings

                try:
                    report["workspaceIsolationRuntimeBindings"] = prepare_workspace_isolation_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("workspace-isolation-runtime-owner-unavailable",
                                       "The reviewed native workspace/index/recall/checkpoint owners could not be verified.") from None
            report["releaseSources"], report["releaseTraces"], report["runtimeDiagnostics"] = [], [], []
            if any(case["operation"] == "transcript-boundary-runtime" for case in runtime_cases):
                from equivalence.transcript_boundary_runtime_bindings import prepare_transcript_boundary_runtime_bindings

                try:
                    report["transcriptBoundaryRuntimeBindings"] = prepare_transcript_boundary_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("transcript-boundary-runtime-owner-unavailable",
                                       "The original transcript boundary owners could not be verified.") from None
            if any(case["operation"] == "durable-session-runtime" for case in runtime_cases):
                from equivalence.durable_session_runtime_bindings import prepare_durable_session_runtime_bindings

                try:
                    report["durableSessionRuntimeBindings"] = prepare_durable_session_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("durable-session-runtime-owner-unavailable",
                                       "The original durable append/context owners could not be verified.") from None
            if flush_execution:
                report["fixtureCaptures"] = []
            if any(case["operation"] == "turn-trust-runtime" for case in runtime_cases):
                from equivalence.turn_trust_runtime_bindings import prepare_turn_trust_runtime_bindings

                try:
                    report["turnTrustRuntimeBindings"] = prepare_turn_trust_runtime_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]),
                    )
                except (OSError, ValueError):
                    raise HarnessError("turn-trust-runtime-owner-unavailable",
                                       "The original mixed-source turn and release tool owners could not be verified.") from None
            new_model_operations = {case["operation"] for case in runtime_cases} & {
                "model-session-runtime", "model-tool-result-runtime", "trust-worker-runtime", "model-tool-error-runtime"}
            model_binding_preparers = {}
            if new_model_operations:
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["modelNodeAuthority"] = prepare_model_node_authority(node)
            if "model-session-runtime" in new_model_operations:
                from equivalence.model_runtime_bindings import prepare_model_session_runtime_bindings

                model_binding_preparers["modelSessionRuntimeBindings"] = prepare_model_session_runtime_bindings
            if "model-tool-result-runtime" in new_model_operations:
                from equivalence.model_runtime_bindings import prepare_model_tool_result_runtime_bindings

                model_binding_preparers["modelToolResultRuntimeBindings"] = prepare_model_tool_result_runtime_bindings
            if "trust-worker-runtime" in new_model_operations:
                from equivalence.trust_worker_runtime_bindings import prepare_trust_worker_runtime_bindings

                model_binding_preparers["trustWorkerRuntimeBindings"] = prepare_trust_worker_runtime_bindings
            if "model-tool-error-runtime" in new_model_operations:
                from equivalence.model_tool_error_bindings import prepare_model_tool_error_runtime_bindings

                model_binding_preparers["modelToolErrorRuntimeBindings"] = prepare_model_tool_error_runtime_bindings
            for name, prepare in model_binding_preparers.items():
                report[name] = prepare(checkout, Path(runtime_config["runtimeRoot"]))
            if any(case["operation"] in {"entry-memory-publication-runtime", "entry-session-publication-runtime",
                    "entry-provider-preparation-runtime"} for case in runtime_cases):
                from equivalence.entry_provenance_bindings import prepare_entry_provenance_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["entryProvenanceRuntimeBindings"] = prepare_entry_provenance_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                report["entryProvenanceNodeAuthority"] = prepare_model_node_authority(node)
            from equivalence.atomic_publication_profile import ATOMIC_PUBLICATION_PROFILES

            atomic_operations = {case["operation"] for case in runtime_cases} & set(ATOMIC_PUBLICATION_PROFILES)
            if atomic_operations:
                from equivalence.atomic_publication_bindings import prepare_atomic_publication_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["atomicPublicationRuntimeBindings"] = prepare_atomic_publication_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                report["atomicPublicationNodeAuthority"] = prepare_model_node_authority(node)
            bootstrap_runtime = any(case["operation"] == "bootstrap-discovery-runtime" for case in runtime_cases)
            if bootstrap_runtime:
                from equivalence.bootstrap_discovery_bindings import prepare_bootstrap_discovery_bindings
                from equivalence.bootstrap_discovery_profile import prepare_bootstrap_node_authority

                try:
                    report["bootstrapDiscoveryRuntimeBindings"] = prepare_bootstrap_discovery_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                    report["bootstrapDiscoveryNodeAuthority"] = prepare_bootstrap_node_authority(node)
                except (OSError, ValueError):
                    raise HarnessError("bootstrap-discovery-owner-unavailable", "The original whole bootstrap callers or approved executable could not be verified.") from None
            if any(case["operation"] in {"memory-budget-runtime", "memory-budget-apply-runtime"} for case in runtime_cases):
                from equivalence.memory_budget_bindings import prepare_memory_budget_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["memoryBudgetRuntimeBindings"] = prepare_memory_budget_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                report["memoryBudgetNodeAuthority"] = prepare_model_node_authority(node)
            if any(case.get("input", {}).get("readRace") is not None for case in runtime_cases):
                from equivalence.get_read_race_profile import prepare_get_read_race_bindings

                report["getReadRaceRuntimeBindings"] = prepare_get_read_race_bindings(Path(runtime_config["runtimeRoot"]))
            if any(case["operation"] == "promotion-ranking-runtime" for case in runtime_cases):
                from equivalence.promotion_ranking_bindings import (
                    prepare_promotion_ranking_bindings, prepare_promotion_ranking_profile,
                )

                report["promotionRankingRuntimeBindings"] = prepare_promotion_ranking_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["promotionRankingProfile"] = prepare_promotion_ranking_profile(node)
            if any(case["operation"] == "promotion-apply-reconcile-runtime" for case in runtime_cases):
                from equivalence.promotion_apply_bindings import prepare_promotion_apply_bindings
                from equivalence.promotion_apply_profile import prepare_promotion_apply_profile

                report["promotionApplyRuntimeBindings"] = prepare_promotion_apply_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["promotionApplyProfile"] = prepare_promotion_apply_profile(node)
            if any(case["operation"] in {"promotion-apply-family-runtime", "deep-consolidation-runtime"} for case in runtime_cases):
                from equivalence.promotion_apply_family_bindings import prepare_family_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["promotionApplyFamilyBindings"] = prepare_family_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                report["promotionApplyFamilyNode"] = prepare_model_node_authority(node)
                if any(case["operation"] == "deep-consolidation-runtime" for case in runtime_cases):
                    from equivalence.promotion_apply_family_bindings import prepare_deep_consolidation_bindings

                    report["deepConsolidationBindings"] = prepare_deep_consolidation_bindings(
                        checkout, Path(runtime_config["runtimeRoot"]))
            if any(case["operation"] == "host-restart-session-runtime" for case in runtime_cases):
                from equivalence.host_restart_publication_bindings import prepare_host_restart_publication_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["hostRestartSessionBindings"] = prepare_host_restart_publication_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["hostRestartSessionNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "host-update-isolation-runtime" for case in runtime_cases):
                from equivalence.host_update_isolation_bindings import prepare_host_update_isolation_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["hostUpdateIsolationBindings"] = prepare_host_update_isolation_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["hostUpdateIsolationNode"] = prepare_model_node_authority(node)
            if any(case["operation"] in {"host-turn-barrier-runtime", "host-turn-barrier-v4-runtime"} for case in runtime_cases):
                from equivalence.host_turn_barrier_bindings import prepare_host_turn_barrier_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["hostTurnBarrierBindings"] = prepare_host_turn_barrier_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["hostTurnBarrierNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "host-turn-barrier-boundaries-runtime" for case in runtime_cases):
                from equivalence.host_turn_barrier_boundaries_bindings import prepare_host_turn_barrier_boundaries_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["hostTurnBarrierBoundariesBindings"] = prepare_host_turn_barrier_boundaries_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["hostTurnBarrierBoundariesNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "index-identity-boundaries-runtime" for case in runtime_cases):
                from equivalence.index_identity_boundaries_bindings import prepare_index_identity_boundaries_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["indexIdentityBoundariesBindings"] = prepare_index_identity_boundaries_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["indexIdentityBoundariesNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "query-sync-outcomes-runtime" for case in runtime_cases):
                from equivalence.query_sync_outcomes_bindings import prepare_query_sync_outcomes_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["querySyncOutcomesBindings"] = prepare_query_sync_outcomes_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["querySyncOutcomesNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "query-sync-boundaries-runtime" for case in runtime_cases):
                from equivalence.query_sync_boundaries_bindings import prepare_query_sync_boundaries_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["querySyncBoundariesBindings"] = prepare_query_sync_boundaries_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["querySyncBoundariesNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "forget-index-fence-v6-runtime" for case in runtime_cases):
                from equivalence.forget_index_fence_bindings import prepare_forget_index_fence_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["forgetIndexFenceBindings"] = prepare_forget_index_fence_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["forgetIndexFenceNode"] = prepare_model_node_authority(node)
            if any(case["operation"] in {"forget-lineage-runtime", "forget-boundaries-runtime"} for case in runtime_cases):
                from equivalence.forget_lineage_bindings import prepare_forget_lineage_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["forgetLineageBindings"] = prepare_forget_lineage_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["forgetLineageNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "recall-signals-runtime" for case in runtime_cases):
                from equivalence.recall_signals_bindings import prepare_recall_signals_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["recallSignalsBindings"] = prepare_recall_signals_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["recallSignalsNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "session-reset-boundaries-runtime" for case in runtime_cases):
                from equivalence.session_reset_boundaries_bindings import prepare_session_reset_boundaries_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["sessionResetBoundariesBindings"] = prepare_session_reset_boundaries_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["sessionResetBoundariesNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "prompt-runtime-context-runtime" for case in runtime_cases):
                from equivalence.prompt_runtime_context_bindings import prepare_prompt_runtime_context_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["promptRuntimeContextBindings"] = prepare_prompt_runtime_context_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["promptRuntimeContextNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "prompt-history-repair-runtime" for case in runtime_cases):
                from equivalence.prompt_history_repair_bindings import prepare_prompt_history_repair_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["promptHistoryRepairBindings"] = prepare_prompt_history_repair_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["promptHistoryRepairNode"] = prepare_model_node_authority(node)
            if any(case["operation"] == "embed-cache-lifecycle-runtime" for case in runtime_cases):
                from equivalence.embedding_cache_lifecycle_bindings import prepare_embedding_cache_lifecycle_bindings
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report["embeddingCacheBindings"] = prepare_embedding_cache_lifecycle_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]))
                report["embeddingCacheNode"] = prepare_model_node_authority(node)
            dreaming_operations = sorted({case["operation"] for case in runtime_cases}.intersection(WORKSPACE_FAMILIES))
            for op in dreaming_operations:
                from equivalence.model_runtime_authority import prepare_model_node_authority

                report[report_key(op, "Bindings")] = prepare_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]), op)
                report[report_key(op, "Node")] = prepare_model_node_authority(node)

            if any(case["operation"] == "workspace-lock-process-runtime" for case in runtime_cases):
                from equivalence.workspace_lock_evidence import source_bindings as lock_source_bindings

                report["workspaceLockBindings"] = lock_source_bindings(checkout)
            observed_release = {}
            for case in runtime_cases:
                # The real manager retains global state owners. Each distinct
                # case gets one fresh process; failed cases are never retried.
                try:
                    native = _oracle(node, ROOT / "equivalence/release-oracle.mjs", checkout, [case],
                                     max(timeout_seconds, 240 if case["operation"] == flush_plan_target.OPERATION
                                         and "unavailable" in case["input"]["responses"].values() else
                                         180 if case["operation"] in {"host-turn-barrier-boundaries-runtime", "query-sync-boundaries-runtime", "forget-index-fence-v6-runtime"} else
                                         120 if case["operation"] in {"host-turn-barrier-runtime", "host-turn-barrier-v4-runtime", "index-identity-boundaries-runtime", "query-sync-outcomes-runtime", "prompt-runtime-context-runtime", "prompt-history-repair-runtime", flush_plan_target.OPERATION, *WORKSPACE_FAMILIES} else 60),
                                     release_runtime=runtime_config)
                except HarnessError:
                    report["failedReferenceCaseId"] = case["id"]
                    raise
                oracle["results"].extend(native["results"])
                for loaded in native["releaseSources"]:
                    observed_release[(loaded["package"], loaded["path"])] = loaded
                report["releaseTraces"].append({"id": case["id"], **native["releaseTrace"]})
                if flush_execution:
                    report["fixtureCaptures"].extend(
                        {"id": case["id"], **capture} for capture in native.get("fixtureCaptures", [])
                    )
                report["runtimeDiagnostics"].extend(
                    {"side": "native", **diagnostic} for diagnostic in native["runtimeDiagnostics"])
                if case["operation"] == "host-turn-barrier-v4-runtime":
                    for diagnostic in native["runtimeDiagnostics"]:
                        host_v4_reference_seals[case["id"], "native"] = {
                            key: diagnostic[key] for key in ("evidenceDirectory", "sha256")}
                if case["operation"] == "forget-index-fence-v6-runtime":
                    for diagnostic in native["runtimeDiagnostics"]:
                        forget_reference_seals[case["id"], "native"] = dict(diagnostic["rawSnapshotReference"])
            try:
                if "workspaceLockBindings" in report and lock_source_bindings(checkout) != report["workspaceLockBindings"]:
                    raise ValueError("The original workspace lock source changed.")
                if prepare_release_runtime(checkout, release_runtime_root) != runtime_config:
                    raise ValueError("Runtime artifacts changed.")
                for op in dreaming_operations:
                    checked_dream_bindings = prepare_bindings(checkout, Path(runtime_config["runtimeRoot"]), op)
                    if checked_dream_bindings != report[report_key(op, "Bindings")] or prepare_model_node_authority(node) != report[report_key(op, "Node")]:
                        raise ValueError("Original dreaming source, artifact or executable changed")
                if "embeddingCacheBindings" in report and (
                        prepare_embedding_cache_lifecycle_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["embeddingCacheBindings"]
                        or prepare_model_node_authority(node) != report["embeddingCacheNode"]):
                    raise ValueError("Original embedding cache source/artifact/executable owners changed.")
                if "recallSignalsBindings" in report and (
                        prepare_recall_signals_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["recallSignalsBindings"]
                        or prepare_model_node_authority(node) != report["recallSignalsNode"]):
                    raise ValueError("Original recall source/artifact/executable owners changed.")
                if "sessionResetBoundariesBindings" in report and (
                        prepare_session_reset_boundaries_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["sessionResetBoundariesBindings"]
                        or prepare_model_node_authority(node) != report["sessionResetBoundariesNode"]):
                    raise ValueError("Original session reset source/artifact/executable owners changed.")
                if "promptRuntimeContextBindings" in report and (
                        prepare_prompt_runtime_context_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["promptRuntimeContextBindings"]
                        or prepare_model_node_authority(node) != report["promptRuntimeContextNode"]):
                    raise ValueError("Original prompt runtime context source/artifact/executable owners changed.")
                if "promptHistoryRepairBindings" in report and (
                        prepare_prompt_history_repair_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["promptHistoryRepairBindings"]
                        or prepare_model_node_authority(node) != report["promptHistoryRepairNode"]):
                    raise ValueError("Original prompt history repair source/artifact/executable owners changed.")
                if "forgetLineageBindings" in report and (
                        prepare_forget_lineage_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["forgetLineageBindings"]
                        or prepare_model_node_authority(node) != report["forgetLineageNode"]):
                    raise ValueError("Original forget source/artifact/executable owners changed.")
                if "deepConsolidationBindings" in report and (
                        prepare_deep_consolidation_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["deepConsolidationBindings"]):
                    raise ValueError("Original consolidation or lineage owner changed during execution")
                if "promotionApplyFamilyBindings" in report and (
                        prepare_family_bindings(checkout, Path(runtime_config["runtimeRoot"])) != report["promotionApplyFamilyBindings"]
                        or prepare_model_node_authority(node) != report["promotionApplyFamilyNode"]):
                    raise ValueError("Whole promotion source/artifact/executable owners changed.")
                if "hostRestartSessionBindings" in report and (
                        prepare_host_restart_publication_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["hostRestartSessionBindings"]
                        or prepare_model_node_authority(node) != report["hostRestartSessionNode"]):
                    raise ValueError("Whole host restart source/artifact/executable owners changed.")
                if "hostUpdateIsolationBindings" in report and (
                        prepare_host_update_isolation_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["hostUpdateIsolationBindings"]
                        or prepare_model_node_authority(node) != report["hostUpdateIsolationNode"]):
                    raise ValueError("Whole host update source/artifact/executable owners changed.")
                if "hostTurnBarrierBindings" in report and (
                        prepare_host_turn_barrier_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["hostTurnBarrierBindings"]
                        or prepare_model_node_authority(node) != report["hostTurnBarrierNode"]):
                    raise ValueError("Whole host turn-barrier source/artifact/executable owners changed.")
                if "hostTurnBarrierBoundariesBindings" in report and (
                        prepare_host_turn_barrier_boundaries_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["hostTurnBarrierBoundariesBindings"]
                        or prepare_model_node_authority(node) != report["hostTurnBarrierBoundariesNode"]):
                    raise ValueError("Whole host turn-barrier boundary source/artifact/executable owners changed.")
                if "indexIdentityBoundariesBindings" in report and (
                        prepare_index_identity_boundaries_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["indexIdentityBoundariesBindings"]
                        or prepare_model_node_authority(node) != report["indexIdentityBoundariesNode"]):
                    raise ValueError("Original index identity boundary source/artifact/executable owners changed.")
                if "querySyncOutcomesBindings" in report and (
                        prepare_query_sync_outcomes_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["querySyncOutcomesBindings"]
                        or prepare_model_node_authority(node) != report["querySyncOutcomesNode"]):
                    raise ValueError("Original query-sync outcome source/artifact/executable owners changed.")
                if "querySyncBoundariesBindings" in report and (
                        prepare_query_sync_boundaries_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["querySyncBoundariesBindings"]
                        or prepare_model_node_authority(node) != report["querySyncBoundariesNode"]):
                    raise ValueError("Original query-sync boundary source/artifact/executable owners changed.")
                if "forgetIndexFenceBindings" in report and (
                        prepare_forget_index_fence_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                        != report["forgetIndexFenceBindings"]
                        or prepare_model_node_authority(node) != report["forgetIndexFenceNode"]):
                    raise ValueError("Original forget/index-fence source/artifact/executable owners changed.")
                for name, prepare in model_binding_preparers.items():
                    if prepare(checkout, Path(runtime_config["runtimeRoot"])) != report[name]:
                        raise ValueError("A model runtime source/export declaration changed.")
                if "entryProvenanceRuntimeBindings" in report:
                    if (prepare_entry_provenance_bindings(checkout, Path(runtime_config["runtimeRoot"])) != report["entryProvenanceRuntimeBindings"]
                            or prepare_model_node_authority(node) != report["entryProvenanceNodeAuthority"]):
                        raise ValueError("Entry source/artifact/profile or executable authority changed.")
                if atomic_operations and (
                        prepare_atomic_publication_bindings(checkout, Path(runtime_config["runtimeRoot"])) != report["atomicPublicationRuntimeBindings"]
                        or prepare_model_node_authority(node) != report["atomicPublicationNodeAuthority"]):
                    raise ValueError("Atomic source/artifact/profile or executable authority changed.")
                if "memoryBudgetRuntimeBindings" in report:
                    if (prepare_memory_budget_bindings(checkout, Path(runtime_config["runtimeRoot"])) != report["memoryBudgetRuntimeBindings"]
                            or prepare_model_node_authority(node) != report["memoryBudgetNodeAuthority"]):
                        raise ValueError("Memory-budget source/artifact/profile or executable authority changed.")
                if "promotionRankingRuntimeBindings" in report:
                    if (prepare_promotion_ranking_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                            != report["promotionRankingRuntimeBindings"]
                            or prepare_promotion_ranking_profile(node) != report["promotionRankingProfile"]):
                        raise ValueError("Promotion rank source, artifact or executable authority changed.")
                if "promotionApplyRuntimeBindings" in report:
                    if (prepare_promotion_apply_bindings(checkout, Path(runtime_config["runtimeRoot"]))
                            != report["promotionApplyRuntimeBindings"]
                            or prepare_promotion_apply_profile(node) != report["promotionApplyProfile"]):
                        raise ValueError("Promotion apply source, artifact or distinct capability changed.")
                if new_model_operations and prepare_model_node_authority(node) != report["modelNodeAuthority"]:
                    raise ValueError("The approved model boundary executable changed.")
                if bootstrap_runtime and (
                    prepare_bootstrap_discovery_bindings(checkout, Path(runtime_config["runtimeRoot"])) != report["bootstrapDiscoveryRuntimeBindings"]
                    or prepare_bootstrap_node_authority(node) != report["bootstrapDiscoveryNodeAuthority"]
                ):
                    raise ValueError("Bootstrap source, artifact, template or executable authority changed.")
                if flush_runtime and prepare_flush_runtime_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]),
                ) != report["flushRuntimeBindings"]:
                    raise ValueError("Flush runtime owner/export changed.")
                if flush_plan and prepare_model_node_authority(node) != report["flushPlanTargetNode"]:
                    raise ValueError("Flush plan executable authority changed.")
                if flush_execution and prepare_flush_execution_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]),
                ) != report["flushExecutionBindings"]:
                    raise ValueError("Flush execution owners or fixture metadata changed.")
                if exact_path_runtime and prepare_exact_path_runtime_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]),
                ) != report["exactPathRuntimeBindings"]:
                    raise ValueError("Exact-path keyword owners or compiled export changed.")
                if importance_project_runtime and prepare_importance_project_runtime_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]),
                ) != report["importanceProjectRuntimeBindings"]:
                    raise ValueError("Importance/project source or compiled owners changed.")
                if search_contract_runtime and prepare_search_contract_runtime_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]),
                ) != report["searchContractRuntimeBindings"]:
                    raise ValueError("Search-tool source or compiled owners changed.")
                if get_contract_runtime and prepare_get_contract_runtime_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]),
                ) != report["getContractRuntimeBindings"]:
                    raise ValueError("Get-tool source or compiled owners changed.")
                if deadline_partial_runtime and prepare_deadline_partial_runtime_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]),
                ) != report["deadlinePartialRuntimeBindings"]:
                    raise ValueError("Deadline/corpus source or compiled owners changed.")
                if session_contract_runtime and prepare_session_admission_runtime_bindings(
                    checkout, Path(runtime_config["runtimeRoot"]),
                ) != report["sessionAdmissionRuntimeBindings"]:
                    raise ValueError("Session admission/visibility source or compiled owners changed.")
            except (OSError, ValueError, RuntimeError):
                raise HarnessError("release-runtime-changed",
                                   "Official runtime artifact bytes changed during comparison.") from None
            report["releaseSources"] = [observed_release[key] for key in sorted(observed_release)]
        scratch_rows = {}
        if scratch_cases:
            retained = ROOT / ".equivalence-results" / "heartbeat-scratch-outcomes"
            retained.mkdir(parents=True, exist_ok=True)
            attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=retained))
            report["heartbeatScratchEvidenceDirectory"] = str(attempt)
            try:
                scratch_rows = heartbeat_scratch_acceptance.run_batch(checkout, node, release_runtime_root, attempt)
            except Exception as error:
                # Preserve the other comparisons and give this entire batch zero credit.
                report["heartbeatScratchError"] = {"name": type(error).__name__, "message": str(error)}
                scratch_rows = {c["id"]: {**c, "status": "blocked", "code": "heartbeat-scratch-evidence-invalid"}
                                for c in scratch_cases}
        report["referenceExecution"] = {
            "trackedTypeScriptCaseIds": [case["id"] for case in source_cases],
            "compiledReleaseCaseIds": [case["id"] for case in (*runtime_cases, *scratch_cases, *interrupted_cases)],
        }
        if dependencies is not None:
            from equivalence.dependencies import validate_dependency_sources

            try:
                if prepare_dependencies(checkout, dependency_root) != dependencies:
                    raise ValueError("Native dependencies changed.")
                validate_dependency_sources(dependencies, oracle.get("dependencySources", []))
                if required_artifact_execution and not oracle.get("dependencySources"):
                    raise ValueError("Native dependency execution evidence is missing.")
                if bindings is not None:
                    current_bindings = _reference_bindings(checkout, cache=cache_bindings,
                                                           publication=publication_bindings,
                                                           reuse_operations=reuse_operations)
                    if current_bindings != bindings:
                        raise ValueError("Binding provenance changed.")
                if policy_source_cases and (prepare_redaction_policy_source_bindings(checkout) != report["redactionPolicySourceBindings"]
                        or prepare_model_node_authority(node) != report["modelNodeAuthority"]):
                    raise ValueError("The isolated all-source policy or executable authority changed.")
            except (OSError, ValueError, RuntimeError):
                raise HarnessError("oracle-dependency-mismatch",
                                   "Native dependency bytes or export provenance changed during execution.") from None
            # Artifact evidence is separate from the committed TypeScript source
            # list. These packages are not presented as files in the Git tree.
            report["dependencies"] = {key: value for key, value in dependencies.items() if key != "packages"}
            report["dependencies"]["packages"] = [
                {key: value for key, value in package.items() if key != "directory"}
                for package in dependencies["packages"]
            ]
            report["dependencySources"] = oracle["dependencySources"]
            report["bindingProjections"] = bindings
            if publication_bindings:
                from equivalence.index_bindings import attest_index_facades, prepare_index_bindings

                try:
                    report["indexFacadeExecution"] = attest_index_facades(
                        prepare_index_bindings(checkout), oracle["sources"])
                except (OSError, ValueError, RuntimeError):
                    raise HarnessError("index-facade-unverified", "The original native index facades were not executed.") from None
        if _adapter_identity() != adapter_hashes:
            raise HarnessError("adapter-changed", "Differential adapters changed during comparison.")
        # A source mutation during comparison invalidates every observed result.
        after = _validate_reference(checkout, node, target)
        if after != report["reference"]:
            raise HarnessError("reference-changed", "The reference checkout changed during comparison.")
        report["sources"] = oracle.get("sources", [])
        heartbeat_source_imports = oracle.get("heartbeatCorpusSourceImports", {})
        if heartbeat_source_imports:
            report["heartbeatCorpusSourceImports"] = heartbeat_source_imports
        if oracle.get("datetimeSourceImports"):
            report["datetimeSourceImports"] = oracle["datetimeSourceImports"]
        if "unicodeSourceImports" in oracle:
            from equivalence.engine_unicode_collation import sdk_unicode_identity

            report["unicodeSdkRuntime"] = sdk_unicode_identity()
            report["unicodeSourceImports"] = oracle["unicodeSourceImports"]
            report["unicodeRuntime"] = oracle["unicodeRuntime"]
        numeric_source_imports = oracle.get("numericSourceImports", {})
        if numeric_source_imports:
            report["numericSourceImports"] = numeric_source_imports
        source_diagnostic_cases = [case for case in source_cases if case["operation"] == "storage-discovery"]
        if source_diagnostic_cases:
            from equivalence.storage_discovery_evidence import validate_storage_discovery_diagnostic

            diagnostics = oracle.get("sourceDiagnostics", [])
            native_discovery = {entry["id"]: entry for entry in diagnostics}
            if (len(native_discovery) != len(diagnostics)
                    or set(native_discovery) != {case["id"] for case in source_diagnostic_cases}):
                raise HarnessError("discovery-evidence-invalid", "Every discovery case needs complete original raw evidence")
            for case in source_diagnostic_cases:
                original = next(row for row in oracle["results"] if row["id"] == case["id"])
                if not original["ok"]:
                    continue
                try:
                    validate_storage_discovery_diagnostic(native_discovery[case["id"]], case["input"],
                                                          original["result"], side="native")
                except (ValueError, TypeError, KeyError):
                    raise HarnessError("discovery-evidence-invalid", "Complete native discovery errors were not retained") from None
            report["sourceDiagnostics"] = [{"side": "native", **entry}
                                           for entry in diagnostics]
        native_rows = {row["id"]: row for row in oracle["results"]}
        interrupted_rows = interrupted_turns.run_batch(
            interrupted_cases, ROOT / ".equivalence-results" / "interrupted-turn-recovery",
            checkout=checkout, node=node, runtime=release_runtime_root)
        python_diagnostic_cases = [*runtime_cases, *source_diagnostic_cases, *policy_source_cases]
        python_diagnostics = (Path(resources.enter_context(tempfile.TemporaryDirectory(
            prefix="memory-python-runtime-evidence-"))) if python_diagnostic_cases else None)
        for case in cases:
            if case["operation"] == interrupted_turns.OPERATION:
                report["cases"].append(interrupted_rows[case["id"]])
                continue
            if case["operation"] == heartbeat_scratch_acceptance.OPERATION:
                report["cases"].append(scratch_rows[case["id"]])
                continue
            row = {"id": case["id"], "requirement": case["requirement"], "covers": case["covers"],
                   "operation": case["operation"], "input": case["input"]}
            for field in ("normalizationPolicy", "driverScope", "declaredDeviation"):
                if field in case:
                    row[field] = case[field]
            native = native_rows[case["id"]]
            if not native["ok"]:
                row.update(status="blocked", code="oracle-case-failed")
                if case["requirement"] == "engine.numeric-boundaries":
                    row["numericOracleError"] = native.get("error")
                # Retain a bounded package identifier for source-graph setup
                # failures, without copying arbitrary exception text (which
                # can contain fixture secrets or host data) into reports.
                error = native.get("error")
                message = error.get("message") if isinstance(error, dict) else None
                if isinstance(message, str):
                    missing_package = re.match(
                        r"Cannot find package '(@?[A-Za-z0-9_.\-/]+)' imported from ", message)
                    if missing_package:
                        row["unavailablePackage"] = missing_package[1]
            else:
                try:
                    native_comparison = native["result"]
                    python_case = deepcopy(case)
                    if case in python_diagnostic_cases:
                        if secret_boundary_inputs.POINTS[0] in case["covers"]:
                            retained = ROOT / ".equivalence-results" / "secret-redaction"
                            retained.mkdir(parents=True, exist_ok=True)
                            directory = Path(tempfile.mkdtemp(prefix="sdk-attempt-", dir=retained))
                            row["sdkEvidenceDirectory"] = str(directory)
                        elif case["operation"] == transcript_family.OPERATION or flush_first_recall.POINT in case["covers"]:
                            family = "flush-first-recall" if flush_first_recall.POINT in case["covers"] else "transcript-boundaries"
                            retained = ROOT / ".equivalence-results" / family
                            retained.mkdir(parents=True, exist_ok=True)
                            if retained.resolve(strict=True) != retained:
                                raise ValueError(f"{family} retention requires its owned directory")
                            directory = Path(tempfile.mkdtemp(prefix="sdk-attempt-", dir=retained))
                        elif case["operation"] in {"provider-overflow-host-runtime", "heartbeat-turn-outcomes-runtime", "compaction-assembly-restart-runtime", "automation-job-outcomes-runtime", "forget-index-fence-v6-runtime", "host-turn-barrier-v4-runtime", "workspace-lock-process-runtime", "automation-job-state-runtime", "index-identity-boundaries-runtime", "query-sync-outcomes-runtime", "query-sync-boundaries-runtime", "forget-lineage-runtime", "forget-boundaries-runtime", "recall-signals-runtime", "embed-cache-lifecycle-runtime", "session-reset-boundaries-runtime", "prompt-runtime-context-runtime", "prompt-history-repair-runtime", "deep-consolidation-runtime", flush_plan_target.OPERATION, *WORKSPACE_FAMILIES}:
                            # Keep the original child paths and bytes for the post-run
                            # semantic replay, including failed SDK captures.
                            family = ("deep-consolidation" if case["operation"] == "deep-consolidation-runtime" else
                                      "flush-plan-target" if case["operation"] == flush_plan_target.OPERATION else
                                      evidence_family(case["operation"]) if case["operation"] in WORKSPACE_FAMILIES else
                                      "compaction-context-assembly" if case["operation"] == "compaction-assembly-restart-runtime" else
                                      "provider-overflow" if case["operation"] == "provider-overflow-host-runtime" else
                                      "heartbeat-turn-outcomes" if case["operation"] == "heartbeat-turn-outcomes-runtime" else
                                      "automation-job-outcomes" if case["operation"] == "automation-job-outcomes-runtime" else
                                      "automation-job-state" if case["operation"] == "automation-job-state-runtime" else
                                      "workspace-locks" if case["operation"] == "workspace-lock-process-runtime" else
                                      "prompt-history-repair" if case["operation"] == "prompt-history-repair-runtime" else
                                      "prompt-runtime-context" if case["operation"] == "prompt-runtime-context-runtime" else
                                      "session-reset-boundaries" if case["operation"] == "session-reset-boundaries-runtime" else
                                      "embedding-cache-lifecycle" if case["operation"] == "embed-cache-lifecycle-runtime" else
                                      "recall-signals" if case["operation"] == "recall-signals-runtime" else
                                      "forget-boundaries" if case["operation"] == "forget-boundaries-runtime" else
                                      "forget-lineage-outcomes" if case["operation"] == "forget-lineage-runtime" else
                                      "host-turn-barrier-v4" if case["operation"] == "host-turn-barrier-v4-runtime" else
                                      "forget-index-fence-v6" if case["operation"] == "forget-index-fence-v6-runtime" else
                                      "query-sync-boundaries" if case["operation"] == "query-sync-boundaries-runtime" else
                                      "query-sync-outcomes" if case["operation"] == "query-sync-outcomes-runtime"
                                      else "index-identity-boundaries")
                            retained = ROOT / ".equivalence-results" / family
                            retained.mkdir(parents=True, exist_ok=True)
                            if case["operation"] in {"prompt-history-repair-runtime", flush_plan_target.OPERATION, *WORKSPACE_FAMILIES} and (
                                    retained.is_symlink() or retained.resolve(strict=True) != retained or not retained.is_dir()):
                                raise ValueError("History SDK retention requires its canonical owned directory")
                            directory = Path(tempfile.mkdtemp(prefix="sdk-attempt-", dir=retained))
                        else:
                            directory = python_diagnostics / hashlib.sha256(case["id"].encode()).hexdigest()
                        python_case["_diagnosticDirectory"] = directory
                    if case in runtime_cases or case in policy_source_cases:
                        row["referenceMode"] = (
                            "authenticated-mixed-original-source-and-release"
                            if case["operation"] == "turn-trust-runtime" else
                            "authenticated-all-source-redaction-policy" if case in policy_source_cases else "authenticated-official-release"
                        )
                    if case["operation"] == "host-turn-barrier-v4-runtime":
                        python_case["_hostTurnBarrierV4Authorities"] = {
                            "node": node, "runtime": runtime_config, "reference_root": checkout}
                    python = python_runner(python_case)
                    if case["requirement"] in {"engine.numeric-boundaries", "engine.unicode-collation"}:
                        row.update(openclaw=native_comparison, python=python)
                    if case["operation"] == "engine-unicode-collation":
                        from equivalence.engine_unicode_collation import validate_source_pair as validate_unicode

                        validate_unicode(case, report["unicodeSourceImports"].get(case["id"]), report["sources"],
                                         report["unicodeRuntime"], native_comparison, python)
                        row["unicodeEvidenceValidated"] = True
                    if case["operation"] == "engine-numeric-boundaries":
                        from equivalence.engine_numeric_family import validate_source_pair

                        validate_source_pair(case, numeric_source_imports.get(case["id"]), report["sources"],
                                             native_comparison, python)
                        row["numericEvidenceValidated"] = True
                    if case in python_diagnostic_cases:
                        evidence = directory / "python-raw.json"
                        if case["operation"] == "forget-index-fence-v6-runtime":
                            snapshot_reference, snapshots = _read_forget_index_fence_raw(directory, "python")
                            forget_reference_seals[case["id"], "python"] = dict(snapshot_reference)
                        else:
                            info = evidence.lstat()
                            _validate_python_runtime_diagnostic_file(info, case["operation"])
                            raw = evidence.read_bytes()
                            snapshots = _json(raw.decode("utf-8"))
                        if case["operation"] in {"forget-lineage-runtime", "forget-boundaries-runtime"} and isinstance(snapshots, dict):
                            snapshots = [snapshots]
                        if not isinstance(snapshots, list):
                            raise ValueError("Runtime diagnostics must retain raw snapshot rows.")
                        if flush_first_recall.POINT in case["covers"]:
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if original.get("validationStatus") != "verified" or len(snapshots) != 1:
                                raise ValueError("First recall requires one authenticated native and one SDK observation")
                            flush_first_recall.validate_phase(case, python, snapshots[0], "python", evidence_directory=directory)
                            sdk_digest = hashlib.sha256(raw).hexdigest()
                            row.update(runtimeEvidenceValidated=True,
                                       flushFirstRecallEvidence={"id": case["id"], "phase": case["input"]["firstRecallPublication"],
                                                                 "nativeSha256": original["sha256"], "sdkSha256": sdk_digest})
                        if secret_boundary_inputs.POINTS[0] in case["covers"]:
                            if len(snapshots) != 1:
                                raise ValueError("The secret boundary caller requires one actual SDK capture")
                            replayed, _ = secret_boundary_evidence.replay_sdk(case, snapshots[0], directory)
                            if not _same_json(replayed, python):
                                raise ValueError("SDK output differs from its reopened process and session")
                            row.update(secretBoundaryEvidenceValidated=True, openclaw=native_comparison, python=python)
                        if case["operation"] in {"automation-job-outcomes-runtime", "compaction-assembly-restart-runtime"}:
                            if case["operation"] == "compaction-assembly-restart-runtime":
                                from equivalence.compaction_assembly import review_pair
                            else:
                                from equivalence.automation_job_outcomes import review_pair

                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            native_comparison, python = review_pair(case, native_comparison, python, original,
                                hashlib.sha256(raw).hexdigest(), directory, report["implementation"])
                            row.update(runtimeEvidenceValidated=True, openclaw=native_comparison, python=python,
                                       sdkEvidenceDirectory=str(directory))
                        if case["operation"] in {"heartbeat-turn-outcomes-runtime", "provider-overflow-host-runtime"}:
                            if case["operation"] == "provider-overflow-host-runtime":
                                from equivalence.provider_overflow_replay import review_pair
                            else:
                                from equivalence.heartbeat_turn_outcomes_replay import review_pair

                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            review_pair(case, original, native_comparison, python, directory, hashlib.sha256(raw).hexdigest(),
                                        report["implementation"])
                            row.update(runtimeEvidenceValidated=True, openclaw=native_comparison, python=python,
                                       sdkEvidenceDirectory=str(directory))
                        if case["operation"] == "automation-job-state-runtime":
                            from equivalence.automation_job_state_evidence import validate_sdk

                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if original.get("validationStatus") != "verified" or len(snapshots) != 1:
                                raise ValueError("Missing authentic scheduled task receipts")
                            validate_sdk(case, snapshots[0], python, directory)
                            row["sdkEvidenceDirectory"] = str(directory)
                            row.update(runtimeEvidenceValidated=True, openclaw=native_comparison, python=python)
                            from equivalence.automation_job_state_replay import make_packet, replay

                            trace = next(t for t in report["releaseTraces"] if t["id"] == case["id"])
                            packet = make_packet(row, original, trace, hashlib.sha256(raw).hexdigest(),
                                                 report["implementation"])
                            (directory / "review.json").write_text(json.dumps(packet) + "\n", encoding="utf8")
                            replay(packet, directory.parent)
                        if case in source_diagnostic_cases:
                            if len(snapshots) != 1:
                                raise ValueError("Discovery requires one complete diagnostic record")
                            validate_storage_discovery_diagnostic(snapshots[0], case["input"], python, side="python")
                        if case["operation"] == "get-contract-runtime" and case["input"].get("observeFilesystem") is True:
                            from equivalence.get_fixture_filesystem import validate_python_get_filesystem_evidence

                            validate_python_get_filesystem_evidence(snapshots, case["input"], python)
                        if case["operation"] in {"promotion-apply-family-runtime", "deep-consolidation-runtime"}:
                            from equivalence.promotion_apply_family_evidence import validate_pair

                            family_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                 "rawSnapshots": snapshots, "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(family_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            validate_pair(case, original["rawSnapshots"][0], snapshots[0], native["result"], python)
                            if case["operation"] == "deep-consolidation-runtime":
                                from equivalence.deep_consolidation_evidence import compare_deep_state
                                family_diagnostic.update(retainedSdkRawPath=str(evidence), sdkRawBytes=len(raw))
                                compared = compare_deep_state(case, original["rawSnapshots"][0], snapshots[0])
                                native_comparison = {**native["result"], "consolidationState": compared[0]}
                                python = {**python, "consolidationState": compared[1]}
                                row["runtimeEvidenceValidated"] = True
                                row.update(openclaw=native_comparison, python=python)
                            family_diagnostic["validationStatus"] = "verified"
                        if case["operation"] == "host-restart-session-runtime":
                            from equivalence.host_restart_session_evidence import validate_pair

                            restart_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                  "rawSnapshots": snapshots, "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(restart_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Host restart requires one authenticated original and SDK capture")
                            validate_pair(case, original["rawSnapshots"][0], snapshots[0], native["result"], python)
                            restart_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                        if case["operation"] == "host-update-isolation-runtime":
                            from equivalence.host_update_isolation_evidence import validate_pair

                            update_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                 "rawSnapshots": snapshots, "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(update_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Host update requires one authenticated original and SDK capture")
                            validate_pair(case, original["rawSnapshots"][0], snapshots[0], native["result"], python)
                            update_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                        if case["operation"] == "host-turn-barrier-v4-runtime":
                            from equivalence.host_turn_barrier_v4_evidence import validate_pair

                            diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                          "rawSnapshots": snapshots, "validationStatus": "unverified",
                                          "evidenceDirectory": str(directory)}
                            report["runtimeDiagnostics"].append(diagnostic)
                            host_v4_reference_seals[case["id"], "python"] = {
                                key: diagnostic[key] for key in ("evidenceDirectory", "sha256")}
                            original = next(item for item in report["runtimeDiagnostics"]
                                            if item["side"] == "native" and item["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Host V4 needs one authenticated original capture per engine")
                            if validate_pair(case, original["rawSnapshots"][0], snapshots[0], native["result"], python,
                                    native_directory=Path(original["evidenceDirectory"]), sdk_directory=directory,
                                    approved_node=node, approved_runtime=runtime_config, approved_reference=checkout,
                                    approved_source_root=ROOT, registered=True) is not True:
                                raise ValueError("Host V4 custody did not affirmatively validate")
                            diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                        if case["operation"] == "host-turn-barrier-runtime":
                            from equivalence.host_turn_barrier_evidence import validate_pair

                            turn_barrier_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                       "rawSnapshots": snapshots, "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(turn_barrier_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Host turn-barrier requires one authenticated original and SDK capture")
                            if validate_pair(case, original["rawSnapshots"][0], snapshots[0], native["result"], python) is not True:
                                raise ValueError("Host turn-barrier custody did not affirmatively validate")
                            turn_barrier_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                        if case["operation"] == "host-turn-barrier-boundaries-runtime":
                            from equivalence.host_turn_barrier_boundaries_evidence import validate_pair

                            boundary_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                   "rawSnapshots": snapshots, "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(boundary_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Host turn-barrier boundaries require one authenticated original and SDK capture")
                            if validate_pair(case, original["rawSnapshots"][0], snapshots[0], native["result"], python) is not True:
                                raise ValueError("Host turn-barrier boundary custody did not affirmatively validate")
                            boundary_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                        if case["operation"] == "index-identity-boundaries-runtime":
                            from equivalence.index_identity_boundaries_evidence import validate_pair

                            identity_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                   "rawSnapshots": snapshots, "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(identity_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Index identity boundaries require one authenticated original and SDK capture")
                            if validate_pair(case, original["rawSnapshots"][0], snapshots[0], native["result"], python) is not True:
                                raise ValueError("Index identity boundary custody did not affirmatively validate")
                            identity_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                        if case["operation"] == "query-sync-outcomes-runtime":
                            from equivalence.query_sync_outcomes_evidence import validate_pair

                            query_sync_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                   "rawSnapshots": snapshots, "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(query_sync_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Query-sync outcomes require one authenticated original and SDK capture")
                            if validate_pair(case, original["rawSnapshots"][0], snapshots[0], native["result"], python, approved_node=node) is not True:
                                raise ValueError("Query-sync outcome custody did not affirmatively validate")
                            query_sync_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                        if case["operation"] == "query-sync-boundaries-runtime":
                            from equivalence.query_sync_boundaries_evidence import validate_pair

                            query_sync_boundary_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                   "rawSnapshots": snapshots, "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(query_sync_boundary_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Query-sync boundaries require one authenticated original and SDK capture")
                            if validate_pair(case, original["rawSnapshots"][0], snapshots[0], native["result"], python, approved_node=node) is not True:
                                raise ValueError("Query-sync boundary custody did not affirmatively validate")
                            query_sync_boundary_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                        if case["operation"] == "forget-index-fence-v6-runtime":
                            forget_diagnostic = {"id": case["id"], "side": "python", "sha256": snapshot_reference["sha256"],
                                                 "rawSnapshotReference": snapshot_reference, "validationStatus": "unverified",
                                                 "evidenceDirectory": str(directory)}
                            report["runtimeDiagnostics"].append(forget_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            _validate_forget_index_fence_pair(
                                case, original, snapshots, native["result"], python,
                                node=node, checkout=checkout, sdk_directory=directory)
                            forget_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                        if case["operation"] in {"forget-lineage-runtime", "forget-boundaries-runtime"}:
                            if case["operation"] == "forget-boundaries-runtime":
                                from equivalence.forget_boundaries_evidence import validate_pair
                            else:
                                from equivalence.forget_lineage_outcomes_evidence import validate_pair

                            lineage_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                  "rawSnapshots": snapshots, "evidenceDirectory": str(directory),
                                                  "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(lineage_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Forget outcomes require one authenticated original and SDK capture")
                            native_comparison, python = validate_pair(
                                case, original["rawSnapshots"][0], snapshots[0], native["result"], python, directory)
                            lineage_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                            row.update(openclaw=native_comparison, python=python)
                        if case["operation"] in WORKSPACE_FAMILIES or case["operation"] == flush_plan_target.OPERATION:
                            if case["operation"] == flush_plan_target.OPERATION:
                                from equivalence.flush_plan_target_evidence import validate_sdk
                            else:
                                validate_sdk = sdk_validator(case["operation"])

                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                          "rawSnapshots": snapshots, "evidenceDirectory": str(directory),
                                          "validationStatus": "unverified"}
                            if case["operation"] == flush_plan_target.OPERATION:
                                diagnostic.update(retainedSdkRawPath=str(evidence), sdkRawBytes=len(raw))
                            report["runtimeDiagnostics"].append(diagnostic)
                            validate_sdk(case, python, snapshots, directory)
                            if original.get("validationStatus") != "verified":
                                raise ValueError(f"Missing authenticated native execution for {case['operation']}")
                            row.update(openclaw=native_comparison, python=python, runtimeEvidenceValidated=True)
                            diagnostic["validationStatus"] = "verified"
                        if case["operation"] == "recall-signals-runtime":
                            from equivalence.recall_signals_evidence import validate_pair

                            recall_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                 "rawSnapshots": snapshots, "evidenceDirectory": str(directory),
                                                 "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(recall_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Recall signals require one authenticated original and SDK capture")
                            native_comparison, python = validate_pair(
                                case, original["rawSnapshots"][0], snapshots[0], native["result"], python, directory)
                            recall_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                            row.update(openclaw=native_comparison, python=python)
                        if case["operation"] == "session-reset-boundaries-runtime":
                            from equivalence.session_reset_boundaries_evidence import validate_pair

                            reset_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                 "rawSnapshots": snapshots, "evidenceDirectory": str(directory),
                                                 "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(reset_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Session reset boundaries require one authenticated original and SDK capture")
                            native_comparison, python = validate_pair(
                                case, original["rawSnapshots"][0], snapshots[0], native["result"], python, directory)
                            reset_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                            row.update(openclaw=native_comparison, python=python)
                        if case["operation"] == "prompt-runtime-context-runtime":
                            from equivalence.prompt_runtime_context_evidence import validate_pair

                            prompt_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                 "rawSnapshots": snapshots, "evidenceDirectory": str(directory),
                                                 "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(prompt_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Prompt runtime context requires one authenticated original and SDK capture")
                            native_comparison, python = validate_pair(
                                case, original["rawSnapshots"][0], snapshots[0], native["result"], python, directory)
                            prompt_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                            row.update(openclaw=native_comparison, python=python)
                        if case["operation"] == "prompt-history-repair-runtime":
                            from equivalence.prompt_history_repair_evidence import validate_pair

                            history_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                 "rawSnapshots": snapshots, "evidenceDirectory": str(directory),
                                                 "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(history_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Prompt history repair requires one authenticated original and SDK capture")
                            native_comparison, python = validate_pair(
                                case, original["rawSnapshots"][0], snapshots[0], native["result"], python, directory)
                            history_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                            row.update(openclaw=native_comparison, python=python)
                        if case["operation"] == "embed-cache-lifecycle-runtime":
                            from equivalence.embedding_cache_lifecycle_evidence import validate_pair

                            cache_diagnostic = {"id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                                "rawSnapshots": snapshots, "evidenceDirectory": str(directory),
                                                "validationStatus": "unverified"}
                            report["runtimeDiagnostics"].append(cache_diagnostic)
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (original.get("validationStatus") != "verified"
                                    or len(original["rawSnapshots"]) != 1 or len(snapshots) != 1):
                                raise ValueError("Embedding cache requires one authenticated original and SDK capture")
                            native_comparison, python = validate_pair(
                                case, original["rawSnapshots"][0], snapshots[0], native["result"], python, directory)
                            cache_diagnostic["validationStatus"] = "verified"
                            row["runtimeEvidenceValidated"] = True
                            row.update(openclaw=native_comparison, python=python)
                        if case["operation"] == "workspace-lock-process-runtime":
                            from equivalence.workspace_lock_evidence import observe_drive

                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            if (len(snapshots) != 1 or len(original["rawSnapshots"]) != 1
                                    or not _same_json(observe_drive(case, snapshots[0], replay_disk=True), python)
                                    or not _same_json(observe_drive(case, original["rawSnapshots"][0], replay_disk=True),
                                                      native_comparison)):
                                raise ValueError("Independent writers did not return their original durable observations")
                            report["runtimeDiagnostics"].append({"id": case["id"], "side": "python",
                                "sha256": hashlib.sha256(raw).hexdigest(), "rawSnapshots": snapshots,
                                "validationStatus": "verified", "rawPath": str(evidence)})
                            row.update(workspaceLockEvidenceValidated=True, openclaw=native_comparison, python=python)
                        if case["operation"] == transcript_family.OPERATION:
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["id"] == case["id"] and d["side"] == "native")
                            row.update(openclaw=native_comparison, python=python)
                            transcript_family.review_pair(case, native_comparison, python,
                                                          original["rawSnapshots"], snapshots)
                            row["runtimeEvidenceValidated"] = True
                        diagnostic_key = "sourceDiagnostics" if case in source_diagnostic_cases else "runtimeDiagnostics"
                        if case["operation"] not in {"host-turn-barrier-v4-runtime", "forget-index-fence-v6-runtime", "workspace-lock-process-runtime", "promotion-apply-family-runtime", "deep-consolidation-runtime", "host-restart-session-runtime",
                                                     "host-update-isolation-runtime", "host-turn-barrier-runtime",
                                                     "host-turn-barrier-boundaries-runtime", "index-identity-boundaries-runtime", "query-sync-outcomes-runtime", "query-sync-boundaries-runtime", "forget-lineage-runtime", "forget-boundaries-runtime", "recall-signals-runtime", "embed-cache-lifecycle-runtime", "session-reset-boundaries-runtime", "prompt-runtime-context-runtime", "prompt-history-repair-runtime", flush_plan_target.OPERATION, *WORKSPACE_FAMILIES}:
                            report[diagnostic_key].append({
                                "id": case["id"], "side": "python", "sha256": hashlib.sha256(raw).hexdigest(),
                                "rawSnapshots": snapshots,
                                **({"retainedSdkRawPath": str(evidence), "sdkRawBytes": len(raw)}
                                   if case["operation"] == transcript_family.OPERATION or flush_first_recall.POINT in case["covers"] else {}),
                                **({"validationStatus": "verified", "evidenceDirectory": str(directory)}
                                   if flush_first_recall.POINT in case["covers"] else {}),
                            })
                    if case["requirement"] == "engine.datetime-regex":
                        from equivalence.datetime_regex_evidence import validate_pair as validate_datetime_pair

                        row.update(openclaw=native_comparison, python=python)
                        from equivalence.datetime_boundary_evidence import observe, POINT as datetime_boundary
                        from equivalence.datetime_boundary_cases import DIAGNOSTIC as date_diagnostic
                        if datetime_boundary in case["covers"] or case["id"] == date_diagnostic:
                            row["datetimeBoundaryEvidence"] = observe(case, report, native_comparison, python)
                        else:
                            validate_datetime_pair(case, report, native_comparison, python)
                            row["datetimeRegexValidated"] = True
                    if case["requirement"] == "engine.numeric-boundaries" and case["operation"] == "promotion-ranking-runtime":
                        from equivalence.engine_numeric_rank import validate_numeric_rank

                        original = next(d for d in report["runtimeDiagnostics"]
                                        if d["side"] == "native" and d["id"] == case["id"])
                        validate_numeric_rank(case, native_comparison, python, original["rawSnapshots"], snapshots)
                        row["numericEvidenceValidated"] = True
                    if case["requirement"] == "heartbeat.turn-decisions" and "heartbeat.turn-decisions.boundaries" in case["covers"]:
                        from equivalence.heartbeat_turn_boundaries import FLUSH, validate_corpus, validate_flush

                        row.update(openclaw=native_comparison, python=python)
                        if case["id"] == FLUSH:
                            original = next(d for d in report["runtimeDiagnostics"]
                                            if d["side"] == "native" and d["id"] == case["id"])
                            for public in (native_comparison, python):
                                validate_flush(case, public, original["rawSnapshots"], snapshots)
                        else:
                            for public in (native_comparison, python):
                                validate_corpus(case, public, report["sources"], heartbeat_source_imports.get(case["id"]))
                        row["heartbeatExclusionEvidenceValidated"] = True
                    if case["id"] in CONFIGURED_IDS or case["id"] in CONFIGURED_RESOLVED:
                        row.update(openclaw=native_comparison, python=python)
                    if case["id"] in CONFIGURED_IDS:
                        sdk_record=next(d for d in reversed(report["runtimeDiagnostics"])
                                        if d["id"]==case["id"] and d["side"]=="python")
                        sdk_record["configuredRecording"]=retain_configured_capture(case["id"],"python",raw,
                            image_root=directory if case["id"]==CONFIGURED_IDS[1] else None)
                    # Reject non-JSON outputs and non-finite values explicitly.
                    python = _json(json.dumps(python, ensure_ascii=False, allow_nan=False))
                    row["status"] = "matched" if _same_json(python, native_comparison) else "mismatched"
                    if case["requirement"] in {"flush.plan-target", "flush.execute-finalize"}:
                        row.update(openclaw=native_comparison, python=python)
                    from equivalence.catalog_migration import HISTORICAL_MISMATCH_REPORT_IDS
                    if (case["operation"] in {"forget-index-fence-v6-runtime", "host-turn-barrier-v4-runtime"}
                            or case["id"] in HISTORICAL_MISMATCH_REPORT_IDS):
                        row.update(python=python, openclaw=native_comparison)
                    if row["status"] == "matched" and any(
                        cell["comparison"] == "uncovered" for cell in row.get("datetimeBoundaryEvidence", ())
                    ):
                        row.update(status="blocked", code="unsupported-date-grammar")
                    if row["status"] == "mismatched":
                        row.update(operation=case["operation"], input=case["input"],
                                   python=python, openclaw=native_comparison)
                except Exception as error:
                    if case["requirement"] == "engine.datetime-regex":
                        row["evidenceError"] = {"name": type(error).__name__, "message": str(error)}
                    if case["requirement"] == "engine.numeric-boundaries":
                        row["numericError"] = {"type": type(error).__name__, "message": str(error)}
                    row.update(status="blocked", code="python-case-failed")
                    if flush_first_recall.POINT in case["covers"]:
                        row["evidenceError"] = {"name": type(error).__name__, "message": str(error)}
                    if case["requirement"] in {"heartbeat.turn-decisions", "compaction.provider-overflow", "sessions.transcript-filtering"}:
                        row["evidenceError"] = {"name": type(error).__name__, "message": str(error)}
                    if case["operation"] in {"compaction-assembly-restart-runtime", "automation-job-outcomes-runtime", "host-turn-barrier-v4-runtime", "forget-index-fence-v6-runtime", "workspace-lock-process-runtime", "promotion-apply-family-runtime", "deep-consolidation-runtime", "host-restart-session-runtime",
                                             "host-update-isolation-runtime", "host-turn-barrier-runtime",
                                             "host-turn-barrier-boundaries-runtime", "index-identity-boundaries-runtime", "query-sync-outcomes-runtime", "query-sync-boundaries-runtime", "forget-lineage-runtime", "forget-boundaries-runtime", "recall-signals-runtime", "embed-cache-lifecycle-runtime", "session-reset-boundaries-runtime", "prompt-runtime-context-runtime", "prompt-history-repair-runtime", flush_plan_target.OPERATION, *WORKSPACE_FAMILIES}:
                        row["evidenceError"] = {"name": type(error).__name__, "message": str(error)}
                    if case["operation"] in {"prompt-history-repair-runtime", flush_plan_target.OPERATION, *WORKSPACE_FAMILIES} and python_diagnostics is not None:
                        _retain_failed_sdk_capture(report, case, python_case.get("_diagnosticDirectory"))
                    if case["operation"] == "host-update-isolation-runtime" and python_diagnostics is not None:
                        _retain_failed_host_update_capture(
                            report, case, python_diagnostics / hashlib.sha256(case["id"].encode()).hexdigest())
                    if case["operation"] in {"host-turn-barrier-runtime", "host-turn-barrier-boundaries-runtime"} and python_diagnostics is not None:
                        _retain_failed_host_turn_barrier_capture(
                            report, case, python_diagnostics / hashlib.sha256(case["id"].encode()).hexdigest())
                finally:
                    if case["operation"] == "forget-index-fence-v6-runtime":
                        # The complete immutable files remain retained. Release the
                        # parsed SDK capture before starting another original child.
                        snapshots = raw = None
            report["cases"].append(row)
        _seal_forget_index_fence_references(report, forget_reference_seals)
        _seal_host_v4_references(report, host_v4_reference_seals)
        if "forgetIndexFenceBindings" in report:
            _seal_forget_index_fence_authorities(
                report, checkout=checkout, node=node, runtime_root=Path(runtime_config["runtimeRoot"]))
        after_implementation = _implementation_identity()
        if after_implementation["sourceSha256"] != report["implementation"]["sourceSha256"]:
            raise HarnessError("implementation-changed", "Python implementation changed during comparison.")
        if _adapter_identity() != adapter_hashes:
            raise HarnessError("adapter-changed", "Differential adapters changed during comparison.")
        by_requirement = {requirement["id"]: [] for requirement in requirements}
        for row in report["cases"]:
            by_requirement[row["requirement"]].append(row)
        restart_complete = _host_restart_session_family_complete(report["cases"])
        update_complete = _host_update_isolation_family_complete(report["cases"])
        turn_barrier_complete = _host_turn_barrier_family_complete(report["cases"])
        turn_barrier_boundaries_complete = _host_turn_barrier_boundaries_family_complete(report["cases"])
        identity_boundaries_complete = _index_identity_boundaries_family_complete(report["cases"])
        query_sync_complete = _query_sync_outcomes_family_complete(report["cases"])
        query_sync_boundaries_complete = _query_sync_boundaries_family_complete(report["cases"])
        forget_index_fence_complete = _forget_index_fence_family_complete(report["cases"])
        from equivalence.forget_index_fence_v6 import POINTS as forget_index_fence_points
        from equivalence.forget_lineage_outcomes import family_complete as forget_outcomes_complete, POINTS as forget_outcome_points

        lineage_outcomes_complete = forget_outcomes_complete(report["cases"])
        report["forgetLineageOutcomesFamilyComplete"] = lineage_outcomes_complete
        from equivalence.forget_boundaries import family_complete as forget_boundaries_complete, POINTS as forget_boundary_points

        boundary_complete = forget_boundaries_complete(report["cases"])
        report["forgetBoundariesFamilyComplete"] = boundary_complete
        from equivalence.recall_signals import family_complete as recall_family_complete, POINTS as recall_points

        recall_complete = recall_family_complete(report["cases"])
        report["recallSignalsFamilyComplete"] = recall_complete
        from equivalence.embedding_cache_lifecycle import family_complete as embedding_family_complete, POINTS as embedding_points

        embedding_complete = embedding_family_complete(report["cases"])
        report["embeddingCacheFamilyComplete"] = embedding_complete
        from equivalence.session_reset_boundaries import family_complete as reset_family_complete, POINTS as reset_points

        reset_complete = reset_family_complete(report["cases"])
        report["sessionResetBoundariesFamilyComplete"] = reset_complete
        from equivalence.prompt_runtime_context import family_complete as prompt_family_complete, POINTS as prompt_points

        prompt_complete = prompt_family_complete(report["cases"])
        report["promptRuntimeContextFamilyComplete"] = prompt_complete
        from equivalence.prompt_history_repair import family_complete as history_family_complete, POINTS as history_points

        history_complete = history_family_complete(report["cases"])
        report["promptHistoryRepairFamilyComplete"] = history_complete
        flush_plan_complete = flush_plan_target.family_complete(report["cases"])
        report["flushPlanTargetFamilyComplete"] = flush_plan_complete
        flush_boundaries = flush_plan_target.boundaries_complete(report["cases"])
        report["flushPlanTargetBoundariesComplete"] = flush_boundaries
        first_recall_complete = flush_first_recall.family_complete(report["cases"])
        report["flushFirstRecallBoundariesComplete"] = first_recall_complete
        secret_boundaries_complete = secret_boundary_evidence.family_complete(report["cases"])
        report["secretRedactionBoundariesComplete"] = secret_boundaries_complete
        from equivalence.configured_redaction import family_complete as configured_complete, POINT as configured_point

        configured = configured_complete(report["cases"])
        report["configuredRedactionOutcomesComplete"] = configured
        dream_points = {configured_point: configured}
        for op, family in WORKSPACE_FAMILIES.items():
            complete = family.family_complete(report["cases"])
            report[report_key(op, "FamilyComplete")] = complete
            dream_points.update(dict.fromkeys(family.POINTS, complete))
        from equivalence.engine_numeric_family import family_complete as numeric_family_complete, POINTS as numeric_points

        from equivalence.heartbeat_turn_boundaries import family_complete as heartbeat_exclusions_complete, POINT as heartbeat_boundary

        heartbeat_complete = heartbeat_exclusions_complete(report["cases"])
        report["heartbeatExclusionsComplete"] = heartbeat_complete
        from equivalence.heartbeat_turn_outcomes import family_complete as heartbeat_outcomes_complete, POINT as heartbeat_outcome

        heartbeat_outcomes = heartbeat_outcomes_complete(report["cases"])
        report["heartbeatTurnOutcomesComplete"] = heartbeat_outcomes
        interrupted_complete = interrupted_turns.family_complete(report["cases"])
        report["interruptedTurnRecoveryComplete"] = interrupted_complete
        transcript_complete = transcript_family.family_complete(report["cases"])
        report["transcriptBoundariesComplete"] = transcript_complete
        scratch_complete = heartbeat_scratch_acceptance.family_complete(report["cases"])
        report["heartbeatScratchOutcomesComplete"] = scratch_complete
        from equivalence.datetime_regex_family import POINTS as datetime_points, family_complete as datetime_family_complete
        datetime_complete = datetime_family_complete(report["cases"])
        report["datetimeRegexFamilyComplete"] = datetime_complete
        from equivalence.provider_overflow_cases import family_complete as overflow_complete, POINTS as overflow_points

        overflow = overflow_complete(report["cases"])
        report["providerOverflowFamilyComplete"] = overflow

        from equivalence.datetime_boundary_evidence import family_complete as date_boundaries_complete, POINT as date_boundary_point
        date_boundaries = date_boundaries_complete(report["cases"])
        report["datetimeRegexBoundaryComplete"] = date_boundaries
        numeric_complete = numeric_family_complete(report["cases"])
        report["engineNumericFamilyComplete"] = numeric_complete
        from equivalence.engine_unicode_collation import family_complete as unicode_family_complete, POINTS as unicode_points

        unicode_complete = unicode_family_complete(report["cases"])
        report["engineUnicodeFamilyComplete"] = unicode_complete

        from equivalence.deep_consolidation import family_complete as deep_family_complete, POINTS as deep_points

        deep_complete = deep_family_complete(report["cases"])
        report["deepConsolidationFamilyComplete"] = deep_complete

        from equivalence.automation_job_state import family_complete as jobs_family_complete, POINT as jobs_point

        jobs_complete = jobs_family_complete(report["cases"])
        report["automationJobStateBoundariesComplete"] = jobs_complete

        from equivalence.workspace_lock_cases import family_complete as lock_family_complete, POINTS as lock_points

        locks_complete = lock_family_complete(report["cases"])
        report["workspaceLockFamilyComplete"] = locks_complete

        from equivalence.compaction_assembly import family_complete as compaction_restarts_complete, POINT as restart_point

        from equivalence.compaction_active_history import family_complete as active_history_complete, POINT as active_history_point

        active_history_verified = active_history_complete(report["cases"])
        report["compactionActiveHistoryComplete"] = active_history_verified
        restarts_complete = compaction_restarts_complete(report["cases"])
        report["compactionAssemblyRestartComplete"] = restarts_complete

        from equivalence.automation_job_outcomes import family_complete as job_outcomes_complete, POINT as job_outcome_point

        outcomes_complete = job_outcomes_complete(report["cases"])
        report["automationJobOutcomesComplete"] = outcomes_complete
        from equivalence.query_sync_boundaries import POINTS as query_sync_boundary_points
        from equivalence.query_sync_outcomes import POINTS as query_sync_points
        from equivalence.index_identity_boundaries import POINTS as identity_boundary_points
        from equivalence.host_restart_session import POINTS as host_restart_points
        from equivalence.host_update_isolation import POINTS as host_update_points
        from equivalence.host_turn_barrier import POINTS as host_turn_barrier_points
        from equivalence.host_turn_barrier_boundaries import POINTS as host_turn_barrier_boundaries_points

        for requirement in requirements:
            rows = by_requirement[requirement["id"]]
            acceptance = []
            for point in requirement["acceptance"]:
                covering = [row for row in rows if point["id"] in row["covers"]]
                acceptance.append({"id": point["id"], "caseIds": [row["id"] for row in covering],
                                   "matchedCaseIds": [row["id"] for row in covering if row["status"] == "matched"
                                                      and (point["id"] not in host_restart_points or restart_complete)
                                                      and (point["id"] not in host_update_points or update_complete)
                                                      and (point["id"] not in host_turn_barrier_points or turn_barrier_complete)
                                                      and (point["id"] not in host_turn_barrier_boundaries_points
                                                           or turn_barrier_boundaries_complete)
                                                      and (point["id"] not in identity_boundary_points
                                                           or identity_boundaries_complete)
                                                      and (point["id"] not in query_sync_points
                                                           or query_sync_complete)
                                                      and (point["id"] not in query_sync_boundary_points
                                                           or query_sync_boundaries_complete)
                                                      and (point["id"] not in forget_index_fence_points
                                                           or forget_index_fence_complete)
                                                      and (point["id"] not in forget_outcome_points
                                                           or lineage_outcomes_complete)
                                                      and (point["id"] not in forget_boundary_points
                                                           or boundary_complete)
                                                      and (point["id"] not in recall_points
                                                           or recall_complete)
                                                      and (point["id"] not in embedding_points
                                                           or embedding_complete)
                                                      and (point["id"] not in reset_points
                                                           or reset_complete)
                                                      and (point["id"] not in prompt_points
                                                           or prompt_complete)
                                                      and (point["id"] not in history_points
                                                           or history_complete)
                                                      and (point["id"] != jobs_point or jobs_complete)
                                                      and (point["id"] != job_outcome_point or outcomes_complete)
                                                      and (point["id"] != heartbeat_boundary or heartbeat_complete)
                                                      and (point["id"] != restart_point or restarts_complete)
                                                      and (point["id"] != active_history_point or active_history_verified)
                                                      and (point["id"] not in flush_plan_target.POINTS or flush_plan_complete)
                                                      and (point["id"] != flush_plan_target.BOUNDARY or flush_boundaries)
                                                      and (point["id"] != flush_first_recall.POINT or first_recall_complete)
                                                      and (point["id"] not in secret_boundary_inputs.POINTS or secret_boundaries_complete)
                                                      and (point["id"] != heartbeat_outcome or heartbeat_outcomes)
                                                      and (point["id"] != transcript_family.POINT or transcript_complete)
                                                      and (point["id"] != interrupted_turns.POINT or interrupted_complete)
                                                      and (point["id"] != heartbeat_scratch_acceptance.POINT or scratch_complete)
                                                      and (point["id"] not in overflow_points or overflow)
                                                      and dream_points.get(point["id"], True)
                                                      and (point["id"] not in datetime_points or datetime_complete)
                                                      and (point["id"] != date_boundary_point or date_boundaries)
                                                      and (point["id"] not in numeric_points or numeric_complete)
                                                      and (point["id"] not in unicode_points or unicode_complete)
                                                      and (point["id"] not in deep_points or deep_complete)
                                                      and (point["id"] not in lock_points or locks_complete)]})
            report["requirements"].append({"id": requirement["id"], "required": requirement["required"],
                                            "acceptance": acceptance, "registeredCases": len(rows)})
        uncovered = [point["id"] for requirement in report["requirements"] if requirement["required"]
                     for point in requirement["acceptance"] if not point["caseIds"]]
        report["uncoveredAcceptance"] = uncovered
        statuses = [row["status"] for row in report["cases"]]
        report["summary"] = {name: statuses.count(name) for name in ("matched", "mismatched", "blocked")}
        report["summary"]["uncoveredAcceptance"] = len(uncovered)
        if "blocked" in statuses:
            report["status"] = "blocked"
        elif "mismatched" in statuses:
            report["status"] = "mismatched"
        elif not smoke and uncovered:
            report["status"] = "incomplete"
        else:
            report["status"] = "passed"
    except HarnessError as error:
        report["errors"].append({"code": error.code, "message": str(error)})
        if error.rejected_evidence is not None:
            # Diagnostics only: successful trace/source/coverage fields stay
            # empty and the validator rejection remains a blocked report.
            report.setdefault("rejectedRuntimeEvidence", []).append(error.rejected_evidence)
        if "failedReferenceCaseId" in report:
            cause = error.__cause__ or error
            frames = [frame for frame in traceback.extract_tb(cause.__traceback__)
                      if Path(frame.filename).is_relative_to(ROOT / "equivalence")]
            report["referenceFailure"] = {
                "caseId": report["failedReferenceCaseId"], "code": error.code,
                "exception": type(cause).__name__,
                "guards": [{"path": str(Path(frame.filename).relative_to(ROOT)), "line": frame.lineno,
                            "statement": (frame.line or "")[:240]} for frame in frames[-2:]],
            }
            # Only publish a cause string when an owned guard spells it out. Runtime
            # substitutions may be numbers; model output and subprocess streams stay raw.
            reason = str(cause)
            if len(reason) <= 240 and "\n" not in reason and reason:
                normalized = re.sub(r"[0-9]+", "#", reason)
                for frame in frames[-2:]:
                    template = re.sub(r"\{[A-Za-z_]\w*\}|[0-9]+", "#", frame.line or "")
                    if f'"{normalized}"' in template or f"'{normalized}'" in template:
                        report["referenceFailure"]["reason"] = reason
                        break
    except Exception:
        report["errors"].append({"code": "harness-failed", "message": "The acceptance harness could not complete."})
    finally:
        resources.close()
    report["durationSeconds"] = round(time.monotonic() - started, 6)
    report["finishedAt"] = datetime.now(timezone.utc).isoformat()
    report["fullScopePassed"] = report["mode"] == "full" and report["status"] == "passed"
    exit_code = 0 if report["status"] == "passed" else 2 if report["status"] == "blocked" else 1
    return report, exit_code
