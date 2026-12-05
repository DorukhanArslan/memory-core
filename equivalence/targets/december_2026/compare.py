"""Run December's versioned comparisons and keep all 128 conditions visible."""

from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from equivalence import recovery_repair
from equivalence.cases import _Result, build_cases, run_python
from equivalence.harness import ROOT, _same_json, _validate_reference
from equivalence.storage_discovery_evidence import validate_storage_discovery_diagnostic
from equivalence.targets.december_2026.seal import digest, seal, wire

HERE = Path(__file__).resolve().parent
VERSION = "v2026.12.3"
# Each measured condition retains all its registered inputs. Other conditions
# stay in the denominator even when their comparison is still unavailable.
FAMILIES = {
    "chunking.entry-provenance",
    "chunking.markdown-boundaries",
    "chunking.utf16-cjk-budget",
    "compaction.memory-budget",
    "dreaming.light",
    "engine.numeric-boundaries",
    "engine.unicode-collation",
    "forget.lineage-tombstones",
    "flush.trigger-usage",
    "indexing.incremental-sync",
    "indexing.transaction-publication",
    "lexical.bm25",
    "lexical.fts-query",
    "lexical.tokenization",
    "promotion.apply-reconcile",
    "promotion.deep-consolidation",
    "promotion.ranking-gates",
    "promotion.recall-signals",
    "prompt.bootstrap-budget",
    recovery_repair.REQUIREMENT,
    "retrieval.exact-path-priority",
    "retrieval.hybrid-scoring",
    "retrieval.mmr",
    "retrieval.temporal-decay",
    "retrieval.vector-scoring",
    "sessions.durable-context",
    "sessions.transcript-filtering",
    "storage.discovery",
    "tools.get-contract",
    "tools.search-contract",
}


def transport(value) -> bytes:
    # Property order can affect the actual serialized source consulted by a fixture.
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()


def git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", cwd, *args], text=True).strip()


def check_sdk() -> dict:
    if git(ROOT, "status", "--porcelain", "--untracked-files=all", "--", "memory_core", "equivalence", "scripts/check_equivalence.py"):
        raise ValueError("Commit the SDK and comparison sources before scoring.")
    return {
        "commit": git(ROOT, "rev-parse", "HEAD"),
        "tree": git(ROOT, "rev-parse", "HEAD:memory_core"),
        "comparisonTree": git(ROOT, "rev-parse", "HEAD:equivalence"),
    }


def json_numbers(value):
    """Encode IEEE-754 values outside JSON exactly as the Node transport does."""
    if isinstance(value, float) and not math.isfinite(value):
        return {"number": "NaN" if math.isnan(value) else "Infinity" if value > 0 else "-Infinity"}
    if isinstance(value, dict):
        return {key: json_numbers(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_numbers(item) for item in value]
    return value


def checked_cases(scope: dict, catalog: dict) -> list[dict]:
    pin = json.loads((HERE / "reference.json").read_bytes())
    if catalog["sourceCommit"] != pin["inputCatalogCommit"] or catalog["sha256"] != pin["inputCatalogSha256"]:
        raise ValueError("Wrong historical catalog identity")
    # The later SDK introduced four host fixtures and retired seventeen original inputs.
    # Restore the exact published catalog without duplicating its 1,657 shared definitions.
    archived = json.loads(gzip.decompress((HERE / "archived-inputs.json.gz").read_bytes()))
    later = set(archived["afterFreeze"])
    candidates = [row for row in build_cases() if row["id"] not in later]
    for index, original in archived["archived"]:
        candidates.insert(index, original)
    if len(candidates) != catalog["cases"] or digest(wire(candidates)) != pin["inputCatalogSha256"]:
        raise ValueError("The complete frozen input catalog has changed")
    if digest(transport(candidates)) != pin["inputOrderSha256"]:
        raise ValueError("Frozen JSON input order has changed")
    grouped = defaultdict(list)
    for case in candidates:
        grouped[case["requirement"]].append(case)
    point_owner = {p["id"]: r["id"] for r in scope["requirements"] for p in r["acceptance"]}
    if len(point_owner) != 128 or set(catalog["families"]) != {
        r["id"] for r in scope["requirements"]
    }:
        raise ValueError("December scope or catalog is incomplete")
    if sum(f["cases"] for f in catalog["families"].values()) != catalog["cases"]:
        raise ValueError("Historical catalog count differs")
    for family in catalog["families"]:
        rows = grouped[family]
        expected = catalog["families"][family]
        if len(rows) != expected["cases"] or digest(wire(rows)) != expected["sha256"]:
            raise ValueError("A frozen input or coverage assignment has changed: " + family)
        if any(point_owner.get(p) != family for row in rows for p in row["covers"]):
            raise ValueError("Foreign coverage assigned to " + family)
    from equivalence.engine_unicode_collation import validate_registration

    validate_registration(candidates)
    return [case for case in candidates if case["requirement"] in FAMILIES]


def repair_observer(operation):
    from equivalence.targets.december_2026 import recovery_artifacts, recovery_index

    return {
        recovery_repair.ARTIFACT: recovery_artifacts,
        recovery_repair.INDEX: recovery_index,
    }[operation]


def python_observation(case: dict, temporary: Path) -> tuple[object, dict | None]:
    op, data = case["operation"], case["input"]
    if op == "durable-session-runtime":
        from equivalence.targets.december_2026.durable_context import observe_sdk

        return observe_sdk(case, temporary)
    if case["requirement"] == "chunking.entry-provenance":
        from equivalence.targets.december_2026.entry_provenance import observe_sdk

        return observe_sdk(case, temporary)
    if op in {"index-lifecycle-runtime", "published-headings-runtime"}:
        from equivalence.targets.december_2026.incremental import observe_sdk

        return observe_sdk(case, temporary)
    if case["requirement"] == recovery_repair.REQUIREMENT:
        return repair_observer(op).observe_sdk(case, temporary)
    if op == "flush-trigger-runtime":
        from equivalence.targets.december_2026.flush_usage import observe_sdk

        return observe_sdk(case, temporary)
    if op == "flush-contract":
        from equivalence.targets.december_2026.flush_contract import observe_sdk

        return observe_sdk(case)
    if op in {"forget-lineage-runtime", "forget-boundaries-runtime"}:
        from equivalence.targets.december_2026.forget_lineage import observe_sdk

        return observe_sdk(case, temporary)
    if op == "dream-light-runtime":
        from equivalence.targets.december_2026.dreaming_light import observe_sdk

        return observe_sdk(case, temporary)
    if op in {"deep-consolidation-runtime", "promotion-apply-family-runtime"}:
        from equivalence.targets.december_2026.apply_reader import observe_sdk

        return observe_sdk(case, temporary)
    if case["requirement"] == "retrieval.exact-path-priority":
        from equivalence.targets.december_2026.exact_path import observe_sdk

        return observe_sdk(case, temporary)
    if op == "engine-unicode-collation":
        from equivalence.engine_unicode_collation import run_sdk

        return run_sdk(data, openclaw_version=VERSION), None
    if op == "engine-numeric-boundaries":
        from equivalence.engine_numeric_boundaries import run_engine_numeric_boundaries

        return run_engine_numeric_boundaries(data, openclaw_version=VERSION), None
    if op == "transcript-boundary-runtime":
        from equivalence.targets.december_2026 import transcript_sources

        return transcript_sources.observe_sdk(case, temporary)
    if op == "recall-signals-runtime":
        from equivalence.targets.december_2026.recall_reader import observe_sdk

        return observe_sdk(case, temporary)
    if op == "promotion-ranking-runtime":
        from equivalence.targets.december_2026.promotion_reader import observe_sdk

        return observe_sdk(case, temporary)
    if case["requirement"] == "compaction.memory-budget":
        from equivalence.targets.december_2026.memory_budget import observe_sdk

        return observe_sdk(case, temporary)
    if case["requirement"] == "tools.search-contract":
        from equivalence.targets.december_2026.search_reader import observe_sdk

        return observe_sdk(case, temporary)
    if case["requirement"] == "tools.get-contract":
        from equivalence.targets.december_2026.get_reader import observe_sdk

        return observe_sdk(case, temporary)
    if op == "fts-query":
        from memory_core.index.fts import build_fts_query

        return build_fts_query(data["text"], openclaw_version=VERSION), None
    if op == "bootstrap-budget":
        # The release suppresses duplicate log events for the lifetime of a process.
        # The frozen independent inputs each start in a fresh process.
        output = subprocess.check_output(
            [sys.executable, "-m", "equivalence.targets.december_2026.budget_case"],
            input=wire(data),
            cwd=ROOT,
        )
        return json.loads(output), None
    if op == "hybrid-scoring":
        from equivalence.hybrid_scoring import run_hybrid_scoring

        return run_hybrid_scoring(data, openclaw_version=VERSION), None
    if op == "tokenization":
        from memory_core.index.mmr import tokenize

        return sorted(tokenize(data["text"], openclaw_version=VERSION)), None
    if op == "mmr":
        from memory_core.index.mmr import apply_mmr_to_hybrid_results

        ranked = apply_mmr_to_hybrid_results(
            [_Result(**item) for item in data["items"]],
            enabled=data["enabled"],
            lambda_=data["lambda"],
            openclaw_version=VERSION,
        )
        return [asdict(item) for item in ranked], None
    if op == "temporal-decay":
        from memory_core.index.temporal_decay import (
            TemporalDecayConfig,
            apply_temporal_decay_to_hybrid_results,
        )

        ranked = apply_temporal_decay_to_hybrid_results(
            [_Result(**item) for item in data["results"]],
            temporal_decay=TemporalDecayConfig(
                enabled=data["enabled"], half_life_days=data["halfLifeDays"]
            ),
            now_ms=data["nowMs"],
            session_source_mtimes=data.get("sessionSourceMtimes"),
            openclaw_version=VERSION,
        )
        return [
            {k: v for k, v in asdict(item).items() if k != "startLine"} for item in ranked
        ], None
    if op == "storage-discovery":
        evidence = temporary / case["id"]
        evidence.mkdir()
        result = run_python({**case, "_diagnosticDirectory": evidence})
        (raw,) = json.loads((evidence / "python-raw.json").read_bytes())
        validate_storage_discovery_diagnostic(raw, data, result, side="python")
        return result, raw
    return run_python(case), None


def compare_results(cases: list[dict], packet: dict, temporary: Path) -> list[dict]:
    if [r["id"] for r in packet["rows"]] != [c["id"] for c in cases]:
        raise ValueError("The native batch did not return exactly the selected cases.")
    rows = []
    for case, native in zip(cases, packet["rows"], strict=True):
        sdk_diag = None
        try:
            result, sdk_diag = python_observation(case, temporary)
            sdk = {"ok": True, "result": json_numbers(result)}
        except Exception as exc:
            sdk = {"ok": False, "error": {"name": type(exc).__name__, "message": str(exc)}}
        status = "blocked"
        validation_error = None
        if native["ok"] and sdk["ok"]:
            try:
                comparable = native["result"], sdk["result"]
                if case["requirement"] == recovery_repair.REQUIREMENT:
                    repair_observer(case["operation"]).validate_pair(
                        case, native["result"], sdk["result"], native["evidence"], sdk_diag, packet,
                    )
                if case["operation"] == "flush-contract":
                    from equivalence.targets.december_2026.flush_contract import validate_source

                    validate_source(case, native["evidence"], packet["sources"])
                if case["operation"] == "flush-trigger-runtime":
                    from equivalence.targets.december_2026.flush_usage import validate_pair

                    validate_pair(case, native, sdk, sdk_diag, packet["installed"])
                if case["operation"] in {"forget-lineage-runtime", "forget-boundaries-runtime"}:
                    if case["operation"] == "forget-boundaries-runtime":
                        from equivalence.forget_boundaries_evidence import validate_december_pair
                    else:
                        from equivalence.forget_lineage_outcomes_evidence import validate_december_pair
                    from equivalence.targets.december_2026.forget_lineage import validate_workers

                    validate_workers(case, native["evidence"], packet["installed"])
                    comparable = validate_december_pair(
                        case, native["result"], sdk["result"], native["evidence"]["diagnostic"],
                        sdk_diag, packet["installed"],
                    )
                if case["operation"] == "durable-session-runtime":
                    from equivalence.targets.december_2026.durable_context import validate_pair

                    validate_pair(case, native["result"], sdk["result"], native["evidence"], sdk_diag)
                if case["requirement"] == "chunking.entry-provenance":
                    from equivalence.targets.december_2026.entry_provenance import validate_pair

                    validate_pair(case, native["result"], native["evidence"], sdk_diag)
                if case["operation"] in {"index-lifecycle-runtime", "published-headings-runtime"}:
                    from equivalence.targets.december_2026.incremental import validate_pair

                    validate_pair(case, native["result"], sdk["result"], native["evidence"], sdk_diag, packet)
                if case["operation"] == "dream-light-runtime":
                    from equivalence.targets.december_2026.dreaming_light import validate_pair

                    validate_pair(case, native["result"], sdk["result"], native["evidence"], sdk_diag)
                if case["operation"] in {"deep-consolidation-runtime", "promotion-apply-family-runtime"}:
                    from equivalence.targets.december_2026.apply_reader import validate_pair

                    validate_pair(case, native["result"], sdk["result"], native["evidence"], sdk_diag)
                if case["requirement"] == "retrieval.exact-path-priority":
                    from equivalence.targets.december_2026.exact_path import validate_pair

                    validate_pair(case, native["result"], sdk["result"], native["evidence"], sdk_diag, packet)
                if case["operation"] == "transcript-boundary-runtime":
                    from equivalence.transcript_boundary_acceptance import review_pair

                    review_pair(case, native["result"], sdk["result"], native["evidence"]["diagnostic"], [sdk_diag])
                if case["operation"] == "recall-signals-runtime":
                    from equivalence.targets.december_2026.recall_reader import validate_pair

                    validate_pair(case, native["result"], sdk["result"], native["evidence"], sdk_diag)
                if case["operation"] == "promotion-ranking-runtime":
                    from equivalence.targets.december_2026.promotion_reader import (
                        CONTROL_ID,
                        validate_pair,
                        validate_supplement,
                    )

                    validate = validate_supplement if case["id"] == CONTROL_ID else validate_pair
                    validate(case, native["result"], sdk["result"], native["evidence"], sdk_diag)
                if case["operation"] == "engine-numeric-boundaries":
                    from equivalence.engine_numeric_family import validate_source_pair

                    validate_source_pair(
                        case,
                        native["evidence"]["sourceImports"],
                        [{"path": path} for path in packet["sources"]],
                        native["result"],
                        sdk["result"],
                        openclaw_version=VERSION,
                    )
                if case["requirement"] == "compaction.memory-budget":
                    from equivalence.targets.december_2026.memory_budget import validate_pair

                    validate_pair(
                        case,
                        native["result"],
                        sdk["result"],
                        native["evidence"]["diagnostic"],
                        sdk_diag,
                    )
                if case["requirement"] == "tools.search-contract":
                    from equivalence.targets.december_2026.search_reader import validate_pair

                    validate_pair(case, native["result"], sdk["result"], native["evidence"], sdk_diag)
                if case["operation"] == "search-contract-runtime":
                    from equivalence.targets.december_2026.exact_path import CONTROL_ID, validate_public_search

                    if case["id"] == CONTROL_ID:
                        validate_public_search(case, native["result"], sdk["result"])
                if case["requirement"] == "tools.get-contract":
                    from equivalence.targets.december_2026.get_reader import validate_pair

                    validate_pair(
                        case,
                        native["result"],
                        sdk["result"],
                        native["evidence"].get("diagnostic"),
                        sdk_diag,
                    )
                if case["operation"] == "engine-unicode-collation":
                    from equivalence.engine_unicode_collation import validate_source_pair

                    validate_source_pair(
                        case,
                        native["evidence"]["sourceImports"],
                        [{"path": path} for path in packet["sources"]],
                        native["evidence"]["unicodeRuntime"],
                        native["result"],
                        sdk["result"],
                    )
                if case["operation"] == "storage-discovery":
                    validate_storage_discovery_diagnostic(
                        native["evidence"]["diagnostic"],
                        case["input"],
                        native["result"],
                        side="native",
                    )
                status = "matched" if _same_json(*comparable) else "mismatched"
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                validation_error = str(exc)
        rows.append(
            {
                "id": case["id"],
                "requirement": case["requirement"],
                "covers": case["covers"],
                "definitionSha256": digest(wire(case)),
                "status": status,
                "native": native,
                "sdk": sdk,
                **({"runtimeEvidenceValidated": status != "blocked"}
                   if case["requirement"] == recovery_repair.REQUIREMENT else {}),
                **({"sdkDiagnostic": sdk_diag} if sdk_diag is not None else {}),
                **({"validationError": validation_error} if validation_error else {}),
            }
        )
    return rows


def tally(scope: dict, rows: list[dict], supplemental=()) -> dict:
    from equivalence.targets.december_2026 import exact_path, flush_usage, incremental, promotion_reader

    required_controls = {
        flush_usage.FAMILY: (flush_usage.RETRY_CONTROL, "current-version usage with real persisted retries"),
        **{name: (incremental.CONTROL_ID, "published heading and paragraph")
           for name in incremental.HEADING_FAMILIES},
        "engine.numeric-boundaries": (promotion_reader.CONTROL_ID, "rank threshold"),
        exact_path.REQUIREMENT: (exact_path.CONTROL_ID, "public filename search"),
    }
    supplemental_status = {row["id"]: row["status"] for row in supplemental}
    points = {}
    for family in scope["requirements"]:
        for point in family["acceptance"]:
            required = [r for r in rows if point["id"] in r["covers"]]
            if family["id"] == recovery_repair.REQUIREMENT:
                if [r["id"] for r in required] != [case["id"] for case in recovery_repair.build_cases()]:
                    raise ValueError("Missing original recovery audit, repair or repeat case")
            if family["id"] == flush_usage.FAMILY:
                expected = flush_usage.registered_ids(point["id"])
                if [row["id"] for row in required] != expected:
                    raise ValueError("Missing registered flush accounting or retry history")
            if point["id"] == "forget.lineage-tombstones.outcomes":
                from equivalence.forget_lineage_outcomes import CASE_HASHES

                if [row["id"] for row in required] != list(CASE_HASHES):
                    raise ValueError("Missing original December forget preview, commit, or repeat case")
            if point["id"] == "forget.lineage-tombstones.boundaries":
                from equivalence.forget_boundaries import CASE_HASHES

                if [row["id"] for row in required] != list(CASE_HASHES):
                    raise ValueError("Missing the original December durable forget admission case")
            if family["id"] == incremental.FAMILY:
                required = [r for r in rows if r["requirement"] == incremental.FAMILY]
                if len(required) != 26:
                    raise ValueError("Missing incremental source or managed index history")
            if family["id"] == "engine.unicode-collation":
                # Both conditions also require the complete ordering of the shared hybrid case.
                from equivalence.engine_unicode_collation import DIAGNOSTIC

                required = [
                    r for r in rows if r["requirement"] == family["id"] or r["id"] == DIAGNOSTIC
                ]
                if len(required) != 4:
                    raise ValueError("Missing Unicode ordering comparison")
            if family["id"] == "sessions.transcript-filtering":
                # Include the diagnostic cases for the same reader, including all archive/observer boundaries.
                boundary = point["id"] == "sessions.transcript-filtering.boundaries"
                required = [r for r in rows if r["requirement"] == family["id"]
                            and r["id"].startswith("transcript-boundary-") == boundary]
                if len(required) != (9 if boundary else 79):
                    raise ValueError("The complete transcript reader comparison is missing")
            counts = Counter(r["status"] for r in required)
            if counts["mismatched"]:
                status = "mismatched"
            elif counts["blocked"]:
                status = "blocked"
            elif required:
                status = "verified"
            else:
                status = "unmeasured"
            result = {"status": status, "cases": len(required), **counts}
            if status == "verified" and family["id"] == recovery_repair.REQUIREMENT:
                if not all(r.get("runtimeEvidenceValidated") is True for r in required):
                    result.update(status="blocked", evidenceGate="physical recovery observations are incomplete")
            if status == "verified" and family["id"] in required_controls:
                control_id, reason = required_controls[family["id"]]
                if supplemental_status.get(control_id) != "matched":
                    result.update(status="blocked", supplementalGate=reason)
            points[point["id"]] = result
    return points


def atomic_write(path: Path, content: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary.write(content)
        temporary_path = Path(temporary.name)
    try:
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def run(checkout: Path, node: Path, package: Path, cache: Path, archive: Path, report: Path) -> int:
    pin = json.loads((HERE / "reference.json").read_bytes())
    scope_path = ROOT / "equivalence/scope.json"
    if digest(scope_path.read_bytes()) != pin["scopeSha256"]:
        raise ValueError("The 128-point contract has changed.")
    reference = _validate_reference(checkout, node, pin)
    if (
        git(checkout, "rev-parse", pin["tag"]) != pin["tagObject"]
        or reference["tree"] != pin["gitTree"]
        or reference["nodeVersion"] != "v" + pin["releaseNode"]
    ):
        raise ValueError("The release tag, Git tree or release Node differs.")
    build = json.loads((package / "dist/build-info.json").read_bytes())
    if build["commit"] != pin["commit"] or build["version"] != pin["tag"][1:]:
        raise ValueError("The installed OpenClaw release does not match the reference.")
    lock = json.loads((package.parent.parent / "package-lock.json").read_bytes())["packages"]
    dependencies = {
        k: [v.get("version"), v.get("integrity"), v.get("inBundle", False)]
        for k, v in lock.items()
        if k
    }
    if (
        digest(wire(dependencies)) != pin["npmDependencySetSha256"]
        or lock["node_modules/openclaw"]["integrity"] != pin["npmIntegrity"]
    ):
        raise ValueError("Install the dependency versions in the December lock.")
    from equivalence.engine_unicode_collation import sdk_unicode_identity

    sdk = check_sdk()
    icu = sdk_unicode_identity()
    if icu["unicode"] != "17.0":
        raise ValueError("Unexpected SDK Unicode profile")
    catalog = json.loads((HERE / "catalog.json").read_bytes())
    scope = json.loads(scope_path.read_bytes())
    from equivalence.engine_numeric_family import (
        validate_registration as validate_numeric_registration,
    )
    from equivalence.targets.december_2026 import exact_path, incremental, promotion_reader

    cases = checked_cases(scope, catalog)
    recovery_repair.validate_registration(cases)
    validate_numeric_registration(cases)
    from equivalence.targets.december_2026 import flush_usage

    controls = [*promotion_reader.supplements(), exact_path.public_search_control(), incremental.heading_control(),
                flush_usage.retry_control()]
    measured = cases + controls
    with tempfile.TemporaryDirectory(prefix="memory-december-comparison-") as name:
        temporary = Path(name)
        env = {
            "HOME": name,
            "OPENCLAW_HOME": name,
            "TZ": "UTC",
            "LANG": "C.UTF-8",
            "CI": "1",
            "PATH": os.defpath,
            "OPENCLAW_NO_RESPAWN": "1",
        }

        def needs_own_process(case):
            return case["operation"] == "bootstrap-budget" or case["operation"].endswith("-runtime")

        groups = [[case] for case in measured if needs_own_process(case)]
        groups.append([case for case in measured if not needs_own_process(case)])

        def observe_native(group):
            home = Path(tempfile.mkdtemp(dir=temporary, prefix="case-"))
            from equivalence.targets.december_2026 import dreaming_light, durable_context, entry_provenance, transcript_sources

            operation = group[0]["operation"] if len(group) == 1 else None
            physical = operation == "transcript-boundary-runtime"
            search = operation == "search-contract-runtime"
            forget = operation in {"forget-lineage-runtime", "forget-boundaries-runtime"}
            repair = (
                repair_observer(operation) if operation and group[0]["requirement"] == recovery_repair.REQUIREMENT
                else None
            )
            worker_env = {}
            entry = bool(operation and group[0]["requirement"] == "chunking.entry-provenance")
            if operation == "durable-session-runtime":
                worker_env = durable_context.worker_environment(group[0], home, package)
            elif repair:
                worker_env = repair.worker_environment(group[0], home, package)
            elif entry:
                worker_env = entry_provenance.worker_environment(group[0], home, package)
            elif operation == "flush-trigger-runtime":
                worker_env = flush_usage.worker_environment(home, package)
            elif physical or search or forget:
                worker_env = transcript_sources.worker_environment(group[0], home, package, freeze_date=physical or forget)
            elif operation == "dream-light-runtime":
                worker_env = dreaming_light.worker_environment(group[0], home, package)
            job = subprocess.run(
                [node, "--experimental-transform-types", HERE / "native.mjs", checkout, package],
                cwd=home,
                env={**env, **worker_env, "HOME": str(home), "OPENCLAW_HOME": str(home), "TMPDIR": str(home)},
                input=transport(group),
                capture_output=True,
                check=True,
                timeout=300,
            )
            batch = json.loads(job.stdout)
            if (search or forget) and batch["rows"][0]["ok"]:
                _, workers, _ = transcript_sources.collect_workers(
                    batch, home, package, expected_now=group[0]["input"]["nowMs"] if forget else None,
                )
                batch["rows"][0]["evidence"]["workers"] = workers
            if operation == "flush-trigger-runtime" and batch["rows"][0]["ok"]:
                _, workers, _ = transcript_sources.collect_workers(batch, home, package, expected_now=flush_usage.NOW_MS)
                batch["rows"][0]["evidence"]["workers"] = workers
            if entry and batch["rows"][0]["ok"]:
                entry_provenance.collect_native(group[0], batch, home, package)
            if operation == "durable-session-runtime":
                durable_context.collect_native(group[0], batch, home, package)
            elif repair and batch["rows"][0]["ok"]:
                repair.collect_native(group[0], batch, home, package, checkout)
            elif physical:
                transcript_sources.collect_native(group[0], batch, home, package)
            elif operation == "dream-light-runtime":
                dreaming_light.collect_native(group[0], batch, home, package)
            return batch, job.stderr.decode(errors="replace")

        packet = {"sources": {}, "installed": {}, "rows": []}
        diagnostics = []
        with ThreadPoolExecutor(max_workers=4) as workers:
            for batch, stderr in workers.map(observe_native, groups):
                if batch["node"] != reference["nodeVersion"]:
                    raise ValueError("Native job ran with a different Node runtime.")
                packet["rows"].extend(batch["rows"])
                for key in ("sources", "installed"):
                    for path, sha in batch[key].items():
                        if packet[key].setdefault(path, sha) != sha:
                            raise ValueError("Release module changed during measurement: " + path)
                if stderr and stderr not in diagnostics:
                    diagnostics.append(stderr)
        positions = {case["id"]: i for i, case in enumerate(measured)}
        packet["rows"].sort(key=lambda row: positions[row["id"]])
        trace = seal(checkout, package, cache, archive, packet)
        paired = compare_results(measured, packet, temporary)
        rows = paired[: len(cases)]
        supplemental = paired[len(cases) :]
    if sdk != check_sdk() or git(checkout, "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("The measured source changed during comparison.")
    conditions = tally(scope, rows, supplemental)
    points = Counter(c["status"] for c in conditions.values())
    counts = Counter(r["status"] for r in rows)
    differences = json.loads((HERE / "known-differences.json").read_bytes())
    if any(point not in conditions for difference in differences for point in difference["conditions"]):
        raise ValueError("External comparison refers to an unknown condition")
    complete = (points["verified"] == len(conditions) == 128 and counts["matched"] == catalog["cases"]
                and not differences)
    adapter_hashes = {
        p.name: digest(p.read_bytes())
        for p in sorted(HERE.iterdir())
        if p.suffix in {".py", ".mjs"}
    }
    raw = gzip.compress(
        transport(
            {
                "definitions": cases,
                "supplementalDefinitions": controls,
                "supplementalObservations": supplemental,
                "observations": rows,
                "loadedPackageFiles": packet["installed"],
                "verifiedInputs": trace,
                "nativeStderr": diagnostics,
            }
        ),
        compresslevel=9,
        mtime=0,
    )
    report.parent.mkdir(parents=True, exist_ok=True)
    # Content-address the raw companion so a retry cannot invalidate an older summary.
    raw_path = report.with_name(f"{report.stem}.{digest(raw)[:16]}.json.gz")
    atomic_write(raw_path, raw)
    with node.open("rb") as binary:
        node_sha = hashlib.file_digest(binary, "sha256").hexdigest()
    summary = {
        "reference": reference,
        "sdk": sdk,
        "scopeSha256": pin["scopeSha256"],
        "historicalInputCatalog": catalog["sourceCommit"],
        "historicalInputSha256": catalog["sha256"],
        "conditionCounts": dict(points),
        "conditions": conditions,
        "caseCounts": dict(counts),
        "measuredCases": len(cases),
        "supplementalCases": {row["id"]: row["status"] for row in supplemental},
        "unmeasuredCases": catalog["cases"] - len(cases),
        "fullScopePassed": complete,
        "separateOpenFindings": differences,
        "nodeSha256": node_sha,
        "sdkUnicode": icu,
        "adapterSha256": adapter_hashes,
        "raw": {"file": raw_path.name, "sha256": digest(raw)},
    }
    atomic_write(report, (json.dumps(summary, ensure_ascii=True, indent=2) + "\n").encode())
    print(
        json.dumps(
            {
                "reference": pin["tag"],
                "points": dict(points),
                "cases": dict(counts),
                "fullScopePassed": complete,
                "report": str(report),
            }
        )
    )
    return 0 if complete else 1
