"""Verify the persisted inputs and complete public decisions of the December rankers."""

import hashlib
import json
from pathlib import Path

from equivalence.engine_numeric_rank import build_rank_cases
from equivalence.promotion_ranking_runtime import run_promotion_ranking
from equivalence.search_contract import _same_json

CONTROL_ID = "december-weighted-persisted-adjacent-scores"
# Final binary64 scores independently observed in the published December ranker.
WEIGHTED_SCORES = tuple(float.fromhex(f"0x1.1a8f6ee4dc45{digit}p-1") for digit in "cdef")
RECALL = "short-term-recall"
PHASE = "short-term-phase-signals"
META = "short-term-meta"


def supplements():
    """A separate frozen discrimination control for December's fixed component weights."""
    (case,) = build_rank_cases()
    case.update(
        id=CONTROL_ID,
        covers=[],
        driverScope="Three adjacent final scores under the December fixed weights.",
        normalizationPolicy="Compare all persisted rows and ordered candidates exactly.",
    )
    value = case["input"]
    for key, raw in (
        ("lower", "0x1.bfffffffffffdp-1"),
        ("center", "0x1.c000000000000p-1"),
        ("upper", "0x1.c000000000004p-1"),
    ):
        entry = value["store"]["entries"][f"numeric-{key}"]
        entry["totalScore"] = entry["maxScore"] = float.fromhex(raw)
    thresholds = (*WEIGHTED_SCORES, WEIGHTED_SCORES[0])
    for query, threshold in zip(value["queries"], thresholds, strict=True):
        query["options"]["minScore"] = threshold
    return [case]


def observe_sdk(case, temporary):
    directory = temporary / case["id"]
    result = run_promotion_ranking(
        case["input"], evidence_directory=directory, openclaw_version="v2026.12.3"
    )
    (raw,) = json.loads((directory / "python-raw.json").read_bytes())
    return result, raw


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _validate_native_store(snapshot, counts, value):
    tables = snapshot["tables"]
    names = [row["name"] for row in snapshot["schema"] if row["type"] == "table"]
    _require(
        set(names) == tables.keys() and len(names) == len(tables),
        "Incomplete SQLite table snapshot",
    )
    (schema,) = tables["schema_meta"]
    _require(
        schema["role"] == "global" and schema["app_version"] == "2026.12.3",
        "Unexpected state database",
    )
    (machine,) = tables["config_machine_state"]
    _require(machine["state_key"] == "cron.defaultStoreKey", "Unexpected host state")
    cron_store = Path(json.loads(machine["value_json"]))
    _require(
        cron_store.is_absolute() and cron_store.parts[-3:] == ("state", "cron", "jobs.json"),
        "Unexpected disposable cron store",
    )
    workspace = str(cron_store.parents[2] / "workspace")
    workspace_hash = hashlib.sha256(workspace.encode()).hexdigest()
    rows = {RECALL: {}, PHASE: {}, META: {}}
    for row in tables["plugin_state_entries"]:
        entry = json.loads(row["value_json"])
        logical_key = entry["key"]
        namespace = row["namespace"]
        _require(
            row["plugin_id"] == "memory-core"
            and namespace in rows
            and row["expires_at"] is None
            and entry["version"] == 1
            and entry["workspaceKey"] == workspace_hash
            and entry["workspaceDir"] == workspace
            and isinstance(logical_key, str)
            and logical_key not in rows[namespace]
            and row["entry_key"]
            == workspace_hash + ":" + hashlib.sha256(logical_key.encode()).hexdigest(),
            "Invalid workspace, key, namespace or duplicate promotion entry in SQLite",
        )
        rows[namespace][logical_key] = entry["value"]
    _require(
        _same_json(counts, {namespace: len(items) for namespace, items in rows.items()}),
        "Observed keyed-store counts differ from SQLite",
    )
    _require(
        _same_json(rows[RECALL], value["store"]["entries"])
        and _same_json(rows[PHASE], value["phase"]["entries"]),
        "SQLite omitted or changed a literal persisted promotion entry",
    )
    _require(
        _same_json(
            rows[META],
            {
                "recall": {"updatedAt": value["store"]["updatedAt"]},
                "phase": {"updatedAt": value["phase"]["updatedAt"]},
            },
        ),
        "SQLite promotion metadata differs from the original writes",
    )


def validate_pair(case, native, sdk, native_raw, sdk_raw):
    value = case["input"]
    _require(
        _same_json(native_raw["sqliteBefore"], native_raw["sqliteAfter"]),
        "A read-only promotion ranking changed native persisted state",
    )
    _validate_native_store(native_raw["sqliteBefore"], native_raw["keyedNamespaces"], value)
    _require(
        _same_json(sdk_raw["input"], value) and _same_json(sdk_raw["output"], sdk),
        "SDK executed a different fixture or returned a partial public observation",
    )
    first, second, *ranks = sdk_raw["calls"]
    _require(
        first["operation"] == "write_recall_store"
        and _same_json(first["arguments"], value["store"])
        and second["operation"] == "seed_phase_file"
        and _same_json(second["arguments"], value["phase"]),
        "Missing genuine SDK recall or phase write",
    )
    for query, call, observed in zip(value["queries"], ranks, sdk["queries"], strict=True):
        _require(
            call["operation"] == "rank_short_term_promotion_candidates"
            and query["label"] == call["label"] == observed["label"]
            and _same_json(call["options"], query["options"])
            and _same_json(call["result"], observed["candidates"]),
            "SDK used different gate inputs or returned partial ranking results",
        )
    before, after = sdk_raw["snapshots"]
    _require(_same_json(before["files"], after["files"]), "Ranking changed the SDK files")
    disk = {}
    for file in before["files"]:
        data = bytes.fromhex(file["hex"])
        _require(
            file["stat"]["size"] == len(data) and file["path"] not in disk,
            "Incomplete or duplicate SDK promotion file",
        )
        disk[file["path"]] = json.loads(data)
    _require(
        _same_json(
            disk,
            {
                "workspace/memory/.dreams/short-term-recall.json": value["store"],
                "workspace/memory/.dreams/phase-signals.json": value["phase"],
            },
        ),
        "SDK filesystem differs from the literal input stores",
    )
    for label, snap in (("before", before), ("after", after)):
        _require(
            snap["phase"] == label and _same_json(snap["logical"], sdk[label]),
            "Missing genuine SDK logical store read",
        )
    _require(
        _same_json(native["before"], native["after"]) and _same_json(sdk["before"], sdk["after"]),
        "Ranking changed logical persisted state",
    )


def validate_supplement(case, native, sdk, native_raw, sdk_raw):
    _require(
        case["id"] == CONTROL_ID and _same_json(case["input"], supplements()[0]["input"]),
        "The December weighted promotion control input changed",
    )
    validate_pair(case, native, sdk, native_raw, sdk_raw)
    _require(_same_json(native, sdk), "December weighted candidates or stores differ")
    upper, center, lower = ("numeric-upper", "numeric-center", "numeric-lower")
    expected = [[upper, center, lower], [upper, center], [upper], [], [upper]]
    for public in (native, sdk):
        candidates = [query["candidates"] for query in public["queries"]]
        _require(
            [[row["key"] for row in group] for group in candidates] == expected,
            "The adjacent thresholds or top-one limit did not discriminate",
        )
        scores = [row["score"] for row in candidates[0]]
        _require(
            all(type(score) is float for score in scores)
            and [score.hex() for score in scores]
            == [x.hex() for x in reversed(WEIGHTED_SCORES[:3])],
            "The three persisted candidates did not receive adjacent weighted binary64 scores",
        )
