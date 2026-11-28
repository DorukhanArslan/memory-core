"""Fresh, model-free equivalence inputs and calls to the actual Python engine.

These adapters translate argument names and serialize results. They contain no
copy of an OpenClaw algorithm and no expected-output snapshots. The reference
side imports the pinned upstream TypeScript implementations at execution time.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import math
import random
from typing import Any


@dataclass(frozen=True)
class _Result:
    path: str
    score: float
    source: str
    snippet: str
    startLine: int = 1


def _case(identifier: str, requirement: str, operation: str, value: dict) -> dict:
    return {"id": identifier, "requirement": requirement, "operation": operation, "input": value}


def _number(value: float | str) -> float:
    # Standard JSON has no NaN/Infinity. Named inputs exercise the actual
    # implementations' non-finite branches without non-standard JSON literals.
    if isinstance(value, str):
        return {"nan": math.nan, "infinity": math.inf, "-infinity": -math.inf}[value]
    return value


def build_cases(*, include_prospective: bool = False) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for name, text in (
        ("empty", ""),
        ("ascii", 'router vlan "prod"'),
        ("punctuation", "!!! -- ?"),
        ("unicode", "İstanbul Αθήνα café 日本語"),
        ("combining", "cafe\u0301 café"),
        ("numbers", "version_2 ٣ ²"),
        ("emoji", "☕ coffee 😀"),
        ("controls", "alpha\n beta\tzero\u200bwidth"),
    ):
        cases.append(_case(f"fts-{name}", "lexical.fts-query", "fts-query", {"text": text}))

    for name, text in (
        ("empty", ""),
        ("ascii", "Router VLAN_42 router"),
        ("cjk-contiguous", "我喜欢你好"),
        ("cjk-separated", "我喜欢hello你好"),
        ("japanese-korean", "カタカナ 한국어"),
        ("outside-alphabet", "Привет 😀 Καλημέρα"),
        ("unicode-casing", "İSTANBUL Straße ＡＢＣ"),
    ):
        cases.append(_case(
            f"tokens-{name}", "lexical.tokenization", "tokenization", {"text": text},
        ))

    generated = random.Random(20260909)
    alphabet = "AB_z09 \t-\"我你カ한 caféİé\u0301😀"
    for index in range(16):
        text = "".join(generated.choice(alphabet) for _ in range(80))
        for operation, requirement, prefix in (
            ("fts-query", "lexical.fts-query", "fts"),
            ("tokenization", "lexical.tokenization", "tokens"),
        ):
            cases.append(_case(
                f"{prefix}-generated-{index:02d}", requirement, operation, {"text": text},
            ))

    for index, rank in enumerate((-100, -3, -1, 0, 1, 3, "nan", "infinity", "-infinity")):
        cases.append(_case(f"bm25-{index:02d}", "lexical.bm25", "bm25", {"rank": rank}))

    now_ms = 1_767_225_600_000  # 2026-01-01T00:00:00Z, fixed on both sides.
    base_results = [
        {"path": "memory/2025-12-02.md", "score": 0.8, "source": "memory", "snippet": "old"},
        {"path": "memory/2026-01-01.md", "score": 0.7, "source": "memory", "snippet": "today"},
        {"path": "memory/2026-01-15.md", "score": 0.6, "source": "memory", "snippet": "future"},
    ]
    decay_inputs = [
        ("disabled", {"results": base_results, "enabled": False}),
        ("dated", {"results": base_results}),
        ("evergreen", {"results": [
            {"path": "MEMORY.md", "score": 0.8, "source": "memory", "snippet": "root"},
            {"path": "USER.md", "score": 0.7, "source": "memory", "snippet": "user"},
            {"path": "memory/topics/coffee.md", "score": 0.6,
             "source": "memory", "snippet": "topic"},
        ]}),
        ("path-shapes", {"results": [
            {"path": "./memory/2025-12-02.md", "score": 0.5, "source": "memory", "snippet": "dot"},
            {"path": "memory\\2025-12-02.md", "score": 0.5,
             "source": "memory", "snippet": "windows"},
            {"path": "memory/2025-02-30.md", "score": 0.5,
             "source": "memory", "snippet": "invalid"},
        ]}),
        ("session-metadata", {"results": [
            {"path": "session-a", "score": 0.8, "source": "sessions", "snippet": "indexed"},
            {"path": "session-b", "score": 0.7, "source": "sessions", "snippet": "unknown"},
        ], "sessionSourceMtimes": {"session-a": now_ms - 30 * 86_400_000}}),
        ("zero-half-life", {"results": base_results, "halfLifeDays": 0}),
    ]
    rng = random.Random(20260909)
    for index in range(4):
        age = rng.randint(1, 120)
        decay_inputs.append((f"seeded-{index:02d}", {
            "results": [{"path": f"session-{index}", "score": rng.randrange(1, 100) / 100,
                         "source": "sessions", "snippet": "fixed-seed"}],
            "sessionSourceMtimes": {f"session-{index}": now_ms - age * 86_400_000},
            "halfLifeDays": rng.choice([7, 14, 30, 60]),
        }))
    for name, arguments in decay_inputs:
        cases.append(_case(f"decay-{name}", "retrieval.temporal-decay", "temporal-decay", {
            "nowMs": now_ms, "enabled": True, "halfLifeDays": 30, **arguments,
        }))

    items = [
        {"path": "memory/a.md", "score": 1.0, "source": "memory",
         "snippet": "router vlan alpha", "startLine": 1},
        {"path": "memory/b.md", "score": 0.9, "source": "memory",
         "snippet": "router vlan alpha duplicate", "startLine": 1},
        {"path": "memory/c.md", "score": 0.8, "source": "memory",
         "snippet": "calendar preference", "startLine": 1},
    ]
    for name, arguments in (
        ("disabled", {"enabled": False}),
        ("balanced", {"lambda": 0.7}),
        ("diversity", {"lambda": 0}),
        ("relevance", {"lambda": 1}),
        ("negative-lambda", {"lambda": -1}),
        ("large-lambda", {"lambda": 2}),
        ("ties", {"items": [{**item, "score": 1.0} for item in items]}),
        ("empty-token-text", {"items": [
            {**items[0], "snippet": " Привет "},
            {**items[1], "snippet": "привет"},
            {**items[2], "snippet": "Пока"},
        ], "lambda": 0}),
        ("cjk-text", {"items": [
            {**items[0], "snippet": "我喜欢咖啡"},
            {**items[1], "snippet": "我喜欢咖啡茶"},
            {**items[2], "snippet": "明天开会"},
        ], "lambda": 0}),
        ("empty-punctuation-text", {"items": [
            {**items[0], "snippet": ""},
            {**items[1], "snippet": "!!!"},
            {**items[2], "snippet": "???"},
        ], "lambda": 0}),
    ):
        cases.append(_case(f"mmr-{name}", "retrieval.mmr", "mmr", {
            "items": items, "enabled": True, "lambda": 0.7, **arguments,
        }))

    for name, first, second, third in (
        ("bom-punctuation", "\ufeff!!!\ufeff", "!!!", "???"),
        ("nbsp-cyrillic", "\u00a0Привет\u00a0", "привет", "Пока"),
        ("unicode-space-cyrillic", "\u2003\u2028Привет\u2029\u3000", "привет", "Пока"),
        ("emoji", "\t😀\r\n", "😀", "😃"),
        ("all-whitespace", " \t\r\n", "", "!!!"),
        ("nel-distinct", "\u0085Привет\u0085", "привет", "Пока"),
        ("separator-distinct", "\u001cПривет\u001c", "привет", "Пока"),
        ("zero-width-distinct", "\u200bПривет\u200b", "привет", "Пока"),
    ):
        cases.append(_case(f"mmr-normalization-{name}", "retrieval.mmr", "mmr", {
            "items": [{**item, "snippet": text}
                      for item, text in zip(items, (first, second, third), strict=True)],
            "enabled": True, "lambda": 0,
        }))
    duplicate_items = [
        {**items[0], "snippet": " Привет "},
        {**items[1], "snippet": "привет"},
        {**items[2], "snippet": "Пока"},
    ]
    for name, arguments in (
        ("balanced", {"lambda": 0.5}),
        ("equal-scores", {"items": [{**item, "score": 1.0} for item in duplicate_items]}),
        ("disabled", {"enabled": False}),
    ):
        cases.append(_case(f"mmr-normalization-{name}", "retrieval.mmr", "mmr", {
            "items": duplicate_items, "enabled": True, "lambda": 0, **arguments,
        }))

    for case in cases:
        operation, identifier = case["operation"], case["id"]
        if operation in ("fts-query", "tokenization"):
            primary = "query" if operation == "fts-query" else "tokens"
            case["covers"] = [f"{case['requirement']}.{primary}"]
            if "-generated-" in identifier:
                case["covers"].append(f"{case['requirement']}.generated")
        elif operation == "bm25":
            case["covers"] = ["lexical.bm25.ranks", "lexical.bm25.boundaries"]
        elif operation == "temporal-decay":
            case["covers"] = ["retrieval.temporal-decay.time-inputs"]
            if identifier in (
                "decay-dated", "decay-evergreen", "decay-path-shapes", "decay-session-metadata",
            ):
                case["covers"].append("retrieval.temporal-decay.sources")
        elif operation == "mmr":
            case["covers"] = ["retrieval.mmr.order"]
            if (identifier in ("mmr-cjk-text", "mmr-empty-punctuation-text", "mmr-empty-token-text")
                    or identifier.startswith("mmr-normalization-")):
                case["covers"].append("retrieval.mmr.text-boundaries")
    from equivalence.index_identity import build_index_identity_cases
    from equivalence.vector_scoring import build_vector_scoring_cases
    from equivalence.hybrid_scoring import build_hybrid_scoring_cases
    from equivalence.exact_path_priority import build_exact_path_priority_cases
    from equivalence.importance_project import build_importance_project_cases
    from equivalence.search_contract import build_search_contract_cases
    from equivalence.get_contract import build_get_contract_cases
    from equivalence.deadline_contract import build_deadline_contract_cases
    from equivalence.session_contract import build_session_contract_cases
    from equivalence.transcript_boundary_fixtures import build_transcript_boundary_cases
    from equivalence.turn_trust_fixtures import build_turn_trust_cases
    from equivalence.embedding_cache import build_embedding_cache_cases
    from equivalence.incremental_index import build_incremental_index_cases
    from equivalence.index_publication import build_index_publication_cases
    from equivalence.index_lifecycle import build_index_lifecycle_cases
    from equivalence.markdown_chunking import build_markdown_chunking_cases
    from equivalence.bootstrap_budget import build_bootstrap_budget_cases
    from equivalence.flush_contract import build_flush_contract_cases
    from equivalence.flush_target import build_flush_target_cases
    from equivalence.flush_runtime import build_flush_runtime_cases
    from equivalence.flush_execution import build_flush_execution_cases
    from equivalence.session_projection import build_session_projection_cases
    from equivalence.storage_discovery import build_storage_discovery_cases
    from equivalence.storage_boundaries import build_workspace_isolation_cases
    from equivalence.storage_paths import build_storage_path_cases
    from equivalence.storage_path_contract import build_storage_path_contract_cases

    cases.extend(build_index_identity_cases())
    cases.extend(build_vector_scoring_cases())
    cases.extend(build_hybrid_scoring_cases())
    cases.extend(build_exact_path_priority_cases())
    cases.extend(build_importance_project_cases())
    cases.extend(build_search_contract_cases())
    cases.extend(build_get_contract_cases())
    cases.extend(build_deadline_contract_cases())
    cases.extend(build_session_contract_cases())
    cases.extend(build_transcript_boundary_cases())
    cases.extend(build_turn_trust_cases())
    from equivalence.durable_session_fixtures import build_durable_session_cases

    cases.extend(build_durable_session_cases())
    cases.extend(build_embedding_cache_cases())
    cases.extend(build_incremental_index_cases())
    cases.extend(build_index_publication_cases())
    cases.extend(build_index_lifecycle_cases())
    cases.extend(build_markdown_chunking_cases())
    cases.extend(build_bootstrap_budget_cases())
    cases.extend(build_flush_contract_cases())
    cases.extend(build_flush_target_cases())
    cases.extend(build_flush_runtime_cases())
    cases.extend(build_flush_execution_cases())
    cases.extend(build_session_projection_cases())
    cases.extend(build_storage_discovery_cases())
    cases.extend(build_workspace_isolation_cases())
    cases.extend(build_storage_path_cases())
    cases.extend(build_storage_path_contract_cases())
    from equivalence.redaction_fixtures import build_redaction_cases

    cases.extend(build_redaction_cases())
    from equivalence.entry_provenance_fixtures import build_entry_provenance_cases

    cases.extend(build_entry_provenance_cases())
    from equivalence.atomic_publication_cases import build_atomic_publication_cases

    cases.extend(build_atomic_publication_cases())
    from equivalence.bootstrap_discovery_fixtures import build_bootstrap_discovery_cases

    cases.extend(build_bootstrap_discovery_cases())
    from equivalence.memory_budget_fixtures import build_memory_budget_cases

    cases.extend(build_memory_budget_cases())
    from equivalence.promotion_ranking_fixtures import build_promotion_ranking_cases

    cases.extend(build_promotion_ranking_cases())
    from equivalence.promotion_apply_family import build_registered_cases

    cases.extend(build_registered_cases())
    from equivalence.host_restart_session import build_cases as build_host_restart_session_cases

    cases.extend(build_host_restart_session_cases())
    from equivalence.host_turn_barrier_v4 import build_cases as build_host_turn_barrier_cases, registered_case

    cases.extend(registered_case(case) for case in build_host_turn_barrier_cases())
    from equivalence.host_update_isolation import build_cases as build_host_update_isolation_cases

    cases.extend(build_host_update_isolation_cases())
    from equivalence.host_turn_barrier_boundaries import build_cases as build_host_turn_barrier_boundaries_cases

    cases.extend(build_host_turn_barrier_boundaries_cases())
    from equivalence.index_identity_boundaries import build_cases as build_identity_boundary_cases

    cases.extend(build_identity_boundary_cases())
    from equivalence.query_sync_outcomes import build_cases as build_query_sync_cases

    cases.extend(build_query_sync_cases())
    from equivalence.query_sync_boundaries import build_cases as build_query_sync_boundary_cases

    cases.extend(build_query_sync_boundary_cases())
    from equivalence.forget_index_fence_v6 import build_cases as build_forget_index_fence_cases

    cases.extend(build_forget_index_fence_cases())
    from equivalence.forget_lineage_outcomes import build_cases as build_forget_lineage_outcomes

    cases.extend(build_forget_lineage_outcomes())
    from equivalence.forget_boundaries import build_cases as build_forget_boundaries

    cases.extend(build_forget_boundaries())
    from equivalence.recall_signals import build_cases as build_recall_signals

    cases.extend(build_recall_signals())
    from equivalence.embedding_cache_lifecycle import build_cases as build_embedding_cache_lifecycle

    cases.extend(build_embedding_cache_lifecycle())
    from equivalence.session_reset_boundaries import build_cases as build_session_reset_boundaries

    cases.extend(build_session_reset_boundaries())
    from equivalence.prompt_runtime_context import build_cases as build_prompt_runtime_context

    cases.extend(build_prompt_runtime_context())
    from equivalence.prompt_history_repair import build_cases as build_prompt_history_repair

    cases.extend(build_prompt_history_repair())
    from equivalence.engine_numeric_family import build_cases as build_engine_numeric_cases

    cases.extend(build_engine_numeric_cases())

    from equivalence.deep_consolidation import build_cases as build_deep_consolidation

    cases.extend(build_deep_consolidation())

    from equivalence.dream_phase_family import FAMILIES

    for family in FAMILIES.values():
        cases.extend(family.build_cases())

    from equivalence.automation_job_state import build_cases as build_automation_jobs

    cases.extend(build_automation_jobs())

    from equivalence.workspace_lock_cases import build_cases as build_workspace_locks

    cases.extend(build_workspace_locks())

    from equivalence.automation_job_outcomes import build_cases as build_automation_outcomes

    cases.extend(build_automation_outcomes())

    from equivalence.heartbeat_turn_boundaries import build_cases as build_heartbeat_exclusions
    from equivalence.heartbeat_turn_outcomes import build_cases as build_heartbeat_outcomes

    cases.extend(build_heartbeat_exclusions())

    from equivalence.compaction_assembly import build_cases as build_compaction_restarts

    cases.extend(build_compaction_restarts())

    from equivalence.recovery_repair import build_cases as build_repair_cases

    cases.extend(build_repair_cases())

    from equivalence.flush_plan_target import build_cases as build_flush_plan_targets

    cases.extend(build_flush_plan_targets())
    cases.extend(build_heartbeat_outcomes())

    from equivalence.recovery_failure import build_cases as build_failure_cases

    cases.extend(build_failure_cases())
    from equivalence.compaction_active_history import build_cases as build_active_history

    cases.extend(build_active_history())

    from equivalence.datetime_regex_family import build_cases as build_datetime_regex

    cases.extend(build_datetime_regex())
    from equivalence.engine_unicode_collation import build_cases as build_unicode_cases

    cases.extend(build_unicode_cases())

    from equivalence.secret_boundary_inputs import build_cases as build_secret_boundaries

    cases.extend(build_secret_boundaries())

    from equivalence.configured_redaction import build_cases as build_configured_redaction

    cases.extend(build_configured_redaction())

    from equivalence.provider_overflow_cases import build_cases as build_provider_overflow

    cases.extend(build_provider_overflow())

    from equivalence.datetime_boundary_cases import build_cases as build_datetime_boundaries

    cases.extend(build_datetime_boundaries())

    from equivalence.heartbeat_scratch_acceptance import build_cases as build_heartbeat_scratch
    cases.extend(build_heartbeat_scratch())
    from equivalence.transcript_boundary_acceptance import covered_case as transcript_archive_case
    cases.append(transcript_archive_case())
    from equivalence.interrupted_turn_acceptance import build_cases as build_interrupted_turns
    cases.extend(build_interrupted_turns())
    from equivalence.flush_plan_target import build_boundary_cases as build_flush_plan_boundaries
    cases.extend(build_flush_plan_boundaries())
    from equivalence.flush_first_recall import build_cases as build_flush_first_recalls
    cases.extend(build_flush_first_recalls())

    if include_prospective:
        from equivalence.flush_contract import build_prospective_flush_contract_cases
        from equivalence.session_projection import build_prospective_session_projection_cases

        registered = {case["id"] for case in cases}
        cases.extend(case for case in (
            *build_prospective_flush_contract_cases(),
            *build_prospective_session_projection_cases(),
        ) if case["id"] not in registered)
    if not include_prospective:
        from equivalence.catalog_migration import definition_authority

        definition_authority(cases, fif_version="v6")
    return cases


def run_python(case: dict[str, Any]) -> Any:
    """Execute the installed Python implementation; never manufacture a match."""
    operation, arguments = case["operation"], case["input"]
    if operation in {"automation-job-outcomes-runtime", "compaction-assembly-restart-runtime"}:
        from tempfile import TemporaryDirectory
        exact = dict(case)
        directory = exact.pop("_diagnosticDirectory", None)
        if operation == "compaction-assembly-restart-runtime":
            from equivalence.compaction_assembly import check_case
            from equivalence.compaction_assembly_sdk import run_sdk
            check_case(exact)
        else:
            from equivalence.automation_job_outcomes import run_python as run_sdk
        if directory is None:
            with TemporaryDirectory() as temp:
                return run_sdk(exact, Path(temp))
        return run_sdk(exact, directory)
    if operation in {"automation-job-state-runtime", "heartbeat-turn-outcomes-runtime", "provider-overflow-host-runtime"}:
        if operation == "provider-overflow-host-runtime":
            from equivalence.provider_overflow_sdk import run_sdk
        elif operation == "heartbeat-turn-outcomes-runtime":
            from equivalence.heartbeat_turn_outcomes_sdk import run_sdk
        else:
            from equivalence.automation_job_state_sdk import run_sdk

        case = dict(case)
        diagnostic = case.pop("_diagnosticDirectory", None)
        if diagnostic is None:
            from tempfile import TemporaryDirectory
            with TemporaryDirectory() as directory:
                return run_sdk(case, Path(directory))
        return run_sdk(case, diagnostic)

    if operation == "workspace-lock-process-runtime":
        from equivalence.workspace_lock_evidence import run_sdk_case

        return run_sdk_case(case)
    if operation == "engine-datetime-clock":
        from equivalence.datetime_regex_family import run_clock

        return run_clock(arguments)
    if operation == "engine-unicode-collation":
        from equivalence.engine_unicode_collation import run_sdk

        return run_sdk(arguments)
    if operation == "engine-numeric-boundaries":
        from equivalence.engine_numeric_boundaries import run_engine_numeric_boundaries

        return run_engine_numeric_boundaries(arguments)
    if operation in {"atomic-commit-runtime", "atomic-append-runtime", "atomic-bootstrap-runtime"}:
        from equivalence.atomic_publication_runtime import run_atomic_publication

        return run_atomic_publication(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"memory-budget-runtime", "memory-budget-apply-runtime"}:
        from equivalence.memory_budget_runtime import run_memory_budget

        return run_memory_budget(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "promotion-apply-reconcile-runtime":
        from equivalence.promotion_apply_runtime import run_promotion_apply_reconcile

        return run_promotion_apply_reconcile(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"promotion-apply-family-runtime", "deep-consolidation-runtime"}:
        from equivalence.promotion_apply_family_sdk import run_family_sdk

        return run_family_sdk(case, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "host-restart-session-runtime":
        from equivalence.host_restart_session import validate_case
        from equivalence.host_restart_sdk import run_host_restart

        validate_case({key: case[key] for key in ("id", "operation", "requirement", "covers", "input")})
        return run_host_restart(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "host-update-isolation-runtime":
        from equivalence.host_update_isolation import validate_case as validate_update_case
        from equivalence.host_update_isolation_sdk import run_host_update_isolation

        validate_update_case({key: case[key] for key in ("id", "operation", "requirement", "covers", "input")})
        return run_host_update_isolation(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "host-turn-barrier-v4-runtime":
        from equivalence.host_turn_barrier_v4 import validate_case

        frozen = {key: case[key] for key in ("id", "operation", "requirement", "covers", "input")}
        validate_case(frozen, registered=True)
        authority = case.get("_hostTurnBarrierV4Authorities")
        if not isinstance(authority, dict) or set(authority) != {"node", "runtime", "reference_root"}:
            raise ValueError("Host V4 SDK execution requires explicit authenticated Native authorities")
        from equivalence.host_turn_barrier_v4_sdk import run_host_turn_barrier_v4_case

        return run_host_turn_barrier_v4_case(frozen, **authority,
            evidence_directory=case.get("_diagnosticDirectory"), registered=True)
    if operation == "host-turn-barrier-runtime":
        from equivalence.host_turn_barrier import validate_case as validate_turn_barrier_case
        from equivalence.host_turn_barrier_sdk import run_host_turn_barrier_case

        validate_turn_barrier_case({key: case[key] for key in ("id", "operation", "requirement", "covers", "input")})
        return run_host_turn_barrier_case(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "host-turn-barrier-boundaries-runtime":
        from equivalence.host_turn_barrier_boundaries import validate_case as validate_turn_barrier_boundaries_case
        from equivalence.host_turn_barrier_boundaries_sdk import run_host_turn_barrier_boundaries_case

        validate_turn_barrier_boundaries_case(
            {key: case[key] for key in ("id", "operation", "requirement", "covers", "input")})
        return run_host_turn_barrier_boundaries_case(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "index-identity-boundaries-runtime":
        from equivalence.index_identity_boundaries import validate_case as validate_identity_boundary_case

        validate_identity_boundary_case(
            {key: case[key] for key in ("id", "operation", "requirement", "covers", "input")})
        from equivalence.index_identity_boundaries_sdk import run_index_identity_boundaries_case

        return run_index_identity_boundaries_case(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "embed-cache-lifecycle-runtime":
        from equivalence.embedding_cache_lifecycle import validate_case as validate_embedding_cache_case
        from equivalence.embedding_cache_lifecycle_sdk import run_embedding_cache_lifecycle

        validate_embedding_cache_case({key: value for key, value in case.items() if key != "_diagnosticDirectory"})
        return run_embedding_cache_lifecycle(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "session-reset-boundaries-runtime":
        from equivalence.session_reset_boundaries import validate_case as validate_reset_boundary_case
        from equivalence.session_reset_boundaries_sdk import run_session_reset_boundaries

        validate_reset_boundary_case({key: value for key, value in case.items() if key != "_diagnosticDirectory"})
        return run_session_reset_boundaries(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "prompt-runtime-context-runtime":
        from equivalence.prompt_runtime_context import validate_case as validate_prompt_context_case
        from equivalence.prompt_runtime_context_sdk import run_prompt_runtime_context

        validate_prompt_context_case({key: value for key, value in case.items() if key != "_diagnosticDirectory"})
        return run_prompt_runtime_context(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "dream-diary-publication-runtime":
        from equivalence.dream_diary_sdk import run_sdk
        return run_sdk({k: v for k, v in case.items() if k != "_diagnosticDirectory"}, case.get("_diagnosticDirectory"))
    if operation == "recovery-forget-interruption-runtime":
        from equivalence.recovery_failure_sdk import run_interrupted_forget
        if case.get("_diagnosticDirectory") is None:
            from tempfile import TemporaryDirectory
            with TemporaryDirectory() as directory:
                return run_interrupted_forget(case, directory)
        return run_interrupted_forget(case, case["_diagnosticDirectory"])
    if operation in {"recovery-artifact-repair-runtime", "recovery-index-repair-runtime"}:
        from equivalence.recovery_repair import ARTIFACT, validate_case
        validate_case(case)
        if operation == ARTIFACT:
            from equivalence.recovery_artifact_sdk import run_sdk
        else:
            from equivalence.recovery_index_repair import run_recovery_index_repair as run_sdk
        return run_sdk(arguments, evidence_directory=case["_diagnosticDirectory"])
    if operation == "dream-deep-runtime":
        from equivalence.dream_deep_sdk import run_sdk

        return run_sdk(case, case.get("_diagnosticDirectory"))
    if operation in {"dream-light-runtime", "dream-rem-runtime"}:
        from equivalence.dream_light_sdk import run_sdk

        return run_sdk(case, case.get("_diagnosticDirectory"))
    if operation == "prompt-history-repair-runtime":
        from equivalence.prompt_history_repair import validate_case as validate_history_repair_case
        from equivalence.prompt_history_repair_sdk import run_prompt_history_repair

        validate_history_repair_case({key: value for key, value in case.items() if key != "_diagnosticDirectory"})
        return run_prompt_history_repair(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "recall-signals-runtime":
        from equivalence.recall_signals import validate_case as validate_recall_signals_case
        from equivalence.recall_signals_sdk import run_recall_signals

        validate_recall_signals_case({key: value for key, value in case.items() if key != "_diagnosticDirectory"})
        return run_recall_signals(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "forget-boundaries-runtime":
        from equivalence.forget_boundaries import validate_case as validate_forget_boundary
        from equivalence.forget_lineage_sdk import run_forget_boundaries

        validate_forget_boundary({key: value for key, value in case.items() if key != "_diagnosticDirectory"})
        if case.get("_diagnosticDirectory") is not None:
            return run_forget_boundaries(arguments, case["_diagnosticDirectory"])
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(prefix="memory-forget-boundaries-sdk-") as directory:
            return run_forget_boundaries(arguments, directory)
    if operation == "forget-lineage-runtime":
        from equivalence.forget_lineage_outcomes import validate_case as validate_forget_outcome
        from equivalence.forget_lineage_sdk import run_forget_lineage

        validate_forget_outcome({key: value for key, value in case.items() if key != "_diagnosticDirectory"})
        if case.get("_diagnosticDirectory") is not None:
            return run_forget_lineage(arguments, case["_diagnosticDirectory"])
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(prefix="memory-forget-lineage-sdk-") as directory:
            return run_forget_lineage(arguments, directory)
    if operation == "query-sync-outcomes-runtime":
        from equivalence.query_sync_outcomes import validate_case as validate_query_sync_case

        validate_query_sync_case(
            {key: case[key] for key in ("id", "operation", "requirement", "covers", "input")})
        from equivalence.query_sync_outcomes_sdk import run_query_sync_outcomes_case

        return run_query_sync_outcomes_case(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "query-sync-boundaries-runtime":
        from equivalence.query_sync_boundaries import validate_case as validate_query_sync_boundary_case

        validate_query_sync_boundary_case(
            {key: case[key] for key in ("id", "operation", "requirement", "covers", "input")})
        from equivalence.query_sync_boundaries_sdk import run_query_sync_boundaries_case

        return run_query_sync_boundaries_case(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "forget-index-fence-v6-runtime":
        from equivalence.forget_index_fence_v6 import validate_case as validate_forget_index_fence_case

        validate_forget_index_fence_case(
            {key: case[key] for key in ("id", "operation", "requirement", "covers", "input")})
        from equivalence.forget_index_fence_sdk import run_forget_index_fence_sdk_case

        return run_forget_index_fence_sdk_case(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "promotion-ranking-runtime":
        from equivalence.promotion_ranking_runtime import run_promotion_ranking

        return run_promotion_ranking(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"entry-memory-publication-runtime", "entry-session-publication-runtime", "entry-provider-preparation-runtime"}:
        from equivalence.entry_provenance_runtime import run_entry_provenance

        return run_entry_provenance(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"redaction-policy-source", "model-session-runtime", "model-tool-result-runtime"}:
        from equivalence.redaction_sdk import run_redaction_policy, run_model_sessions, run_model_tool_result

        if operation == "model-session-runtime" and "trust.secret-redaction.boundaries" in case.get("covers", ()):
            return run_model_sessions(arguments, evidence_directory=case.get("_diagnosticDirectory"), retain_database=True)
        runner = {"redaction-policy-source": run_redaction_policy, "model-session-runtime": run_model_sessions,
                  "model-tool-result-runtime": run_model_tool_result}[operation]
        from equivalence.configured_redaction import IDS as configured_ids

        if case["id"] == configured_ids[1]:
            return run_model_sessions(arguments, evidence_directory=case.get("_diagnosticDirectory"), retain_phase_images=True)
        return runner(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "trust-worker-runtime":
        from equivalence.trust_worker_profile import run_trust_worker

        return run_trust_worker(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "model-tool-error-runtime":
        from equivalence.tool_error_profile import run_tool_error_profile

        return run_tool_error_profile(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "bootstrap-discovery-runtime":
        from equivalence.bootstrap_discovery_sdk import run_bootstrap_discovery

        return run_bootstrap_discovery(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "turn-trust-runtime":
        from equivalence.turn_trust_runtime import run_turn_trust

        return run_turn_trust(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "transcript-boundary-runtime":
        from equivalence.transcript_boundaries import run_transcript_boundary

        return run_transcript_boundary(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "durable-session-runtime":
        from equivalence.durable_sessions import run_durable_sessions

        return run_durable_sessions(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "workspace-isolation-runtime":
        from equivalence.storage_boundaries import run_workspace_isolation

        return run_workspace_isolation(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"session-contract", "session-contract-runtime", "session-contract-helper-runtime"}:
        from equivalence.session_contract import run_session_contract

        return run_session_contract(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"deadline-partial", "deadline-partial-runtime", "deadline-partial-get-runtime"}:
        from equivalence.deadline_contract import run_deadline_contract

        return run_deadline_contract(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"get-contract", "get-contract-runtime", "get-contract-helper-runtime"}:
        from equivalence.get_contract import run_get_contract

        return run_get_contract(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"search-contract", "search-contract-runtime", "search-contract-helper-runtime"}:
        from equivalence.search_contract import run_search_contract

        return run_search_contract(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"importance-project", "importance-project-runtime"}:
        from equivalence.importance_project import run_importance_project

        return run_importance_project(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation in {"exact-path-priority", "exact-path-runtime"}:
        from equivalence.exact_path_priority import run_exact_path_priority

        return run_exact_path_priority(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "hybrid-scoring":
        from equivalence.hybrid_scoring import run_hybrid_scoring

        return run_hybrid_scoring(arguments)
    if operation == "vector-scoring":
        from equivalence.vector_scoring import run_vector_scoring

        return run_vector_scoring(arguments)
    if operation == "markdown-chunking":
        from equivalence.markdown_chunking import run_markdown_chunking

        return run_markdown_chunking(arguments)
    if operation == "bootstrap-budget":
        from equivalence.bootstrap_budget import run_bootstrap_budget

        return run_bootstrap_budget(arguments)
    if operation == "flush-contract":
        from equivalence.flush_contract import run_flush_contract

        return run_flush_contract(arguments)
    if operation == "flush-target":
        from equivalence.flush_target import run_flush_target

        return run_flush_target(arguments)
    if operation == "session-projection":
        from equivalence.session_projection import run_session_projection

        return run_session_projection(arguments)
    if operation == "index-publication":
        from equivalence.index_publication import run_index_publication

        return run_index_publication(arguments)
    if operation == "index-lifecycle-runtime":
        from equivalence.index_lifecycle import run_index_lifecycle

        return run_index_lifecycle(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "flush-trigger-runtime":
        from equivalence.flush_runtime import run_flush_runtime

        return run_flush_runtime(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "flush-plan-target-runtime":
        from equivalence.flush_plan_target_sdk import run_sdk

        registered = dict(case)
        directory = registered.pop("_diagnosticDirectory", None)
        return run_sdk(registered, directory)
    if operation == "flush-execution-runtime":
        from equivalence.flush_execution import run_flush_execution

        return run_flush_execution(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "embedding-cache":
        from equivalence.embedding_cache import run_embedding_cache

        return run_embedding_cache(arguments)
    if operation == "incremental-index":
        from equivalence.incremental_index import run_incremental_index

        return run_incremental_index(arguments)
    if operation == "index-identity":
        from equivalence.index_identity import run_index_identity

        return run_index_identity(arguments)
    if operation == "storage-discovery":
        from equivalence.storage_discovery import run_storage_discovery

        return run_storage_discovery(arguments, evidence_directory=case.get("_diagnosticDirectory"))
    if operation == "storage-read-paths":
        from equivalence.storage_paths import run_storage_paths

        return run_storage_paths(arguments)
    if operation == "fts-query":
        from memory_core.index.fts import build_fts_query

        return build_fts_query(arguments["text"])
    if operation == "bm25":
        from memory_core.index.fts import bm25_rank_to_score

        return bm25_rank_to_score(_number(arguments["rank"]))
    if operation == "tokenization":
        from memory_core.index.mmr import tokenize

        # The return contract is a mathematical set, not Python/JS set iteration order.
        return sorted(tokenize(arguments["text"]))
    if operation == "temporal-decay":
        from memory_core.index.temporal_decay import (
            TemporalDecayConfig,
            apply_temporal_decay_to_hybrid_results,
        )

        results = [_Result(**value) for value in arguments["results"]]
        result = apply_temporal_decay_to_hybrid_results(
            results,
            temporal_decay=TemporalDecayConfig(
                enabled=arguments["enabled"], half_life_days=arguments["halfLifeDays"],
            ),
            now_ms=arguments["nowMs"],
            session_source_mtimes=arguments.get("sessionSourceMtimes"),
        )
        # startLine is not part of this operation's input, so do not add it to the result.
        return [{key: value for key, value in asdict(item).items() if key != "startLine"}
                for item in result]
    if operation == "mmr":
        from memory_core.index.mmr import apply_mmr_to_hybrid_results

        result = apply_mmr_to_hybrid_results(
            [_Result(**value) for value in arguments["items"]],
            enabled=arguments["enabled"], lambda_=arguments["lambda"],
        )
        return [asdict(item) for item in result]
    raise ValueError(f"Unsupported equivalence operation: {operation}")
