"""Bind every registered December native and SDK budget result to its real persisted observations."""

import json
from pathlib import Path

from equivalence.get_contract import map_get_fixture_paths
from equivalence.memory_budget_evidence import validate_memory_budget_observations
from equivalence.memory_budget_profile import validate_memory_budget_input
from equivalence.memory_budget_runtime import run_memory_budget
from equivalence.harness import _same_json

HELPER = "dist/memory-budget-CRyABw9N.mjs"
APPLY = {
    HELPER,
    "dist/short-term-promotion-CaW2XC84.mjs",
    "dist/short-term-promotion-memory-write-BVf43A_d.mjs",
    "dist/dreaming-dreams-file-BDSlVgsf.mjs",
    "dist/memory-workspace-files-B3t2B-9Z.mjs",
    "dist/dreaming-state-Cet9ZTRp.mjs",
    "dist/time-BgopdjUE.mjs",
    "dist/plugin-sdk/plugin-state-store-runtime.js",
    "dist/plugin-state-store-Bd6E1R1w.mjs",
    "dist/memory-host-events-DMiIqc6B.mjs",
    "dist/event-store-PFrYWD3X.mjs",
}
KEYED_ENV = {
    "HOME",
    "OPENCLAW_HOME",
    "OPENCLAW_STATE_DIR",
    "OPENCLAW_CONFIG_PATH",
    "TMPDIR",
    "FS_SAFE_NATIVE_MODE",
}


def observe_sdk(case, temporary):
    directory = Path(temporary) / "sdk-budget" / case["id"]
    result = run_memory_budget(case["input"], evidence_directory=directory)
    (raw,) = json.loads((directory / "python-raw.json").read_bytes())
    return result, raw


def validate_pair(case, native, sdk, native_raw, sdk_raw):
    value = case["input"]
    validate_memory_budget_input(value)
    raw, worker = native_raw["raw"], native_raw["worker"]
    runtime = raw["runtime"]
    if not (
        worker["isMainThread"]
        and raw["pid"] == worker["pid"] > 0
        and raw["ppid"] == worker["ppid"] > 0
        and runtime["nodeVersion"] == worker["node"] == "v24.22.1"
        and runtime["icuVersion"] == worker["icu"] == "78.3"
        and runtime["unicodeVersion"] == worker["unicode"] == "17.0"
        and runtime["sha256"] == "e32e2d16081cf644f88392934288086e7662529d0d43277c34f7aad2207cfafb"
        and _same_json(raw["input"], value)
        and _same_json(sdk_raw["input"], value)
    ):
        raise ValueError("Budget owner, process, or input differs")
    base = Path(raw["fixtureBase"])
    if not (
        base.is_absolute()
        and base.name.startswith("native-memory-budget-")
        and raw["config"]
        == {
            "logging": {
                "level": "silent",
                "consoleLevel": "silent",
                "file": str(base / "native.log"),
            }
        }
        and raw["ownedEnvironment"]
        == {
            "OPENCLAW_STATE_DIR": str(base / "state"),
            "OPENCLAW_CONFIG_PATH": str(base / "config.json"),
        }
    ):
        raise ValueError("Budget owner used a different workspace or config")
    if raw["clock"] != {
        "owner": "node:test",
        "apis": ["Date"],
        "nowMs": value["nowMs"],
        "dateConstructorReplaced": True,
        "setTimeoutUnchanged": True,
        "performanceNowUnchanged": True,
    }:
        raise ValueError("Budget owner used a different clock")
    is_apply = case["operation"] == "memory-budget-apply-runtime"
    if not (APPLY if is_apply else {HELPER}).issubset(native_raw["modules"]):
        raise ValueError("A required release module did not load in the measured process")
    if is_apply:
        if native_raw["addons"].get("@openclaw/fs-safe-linux-x64-gnu/fs-safe-native.node") != (
            "1b90dea7f5ca90a442d76d0a20c1363fed7c09aa9d772e4e88ff6c716e039b4c"
        ):
            raise ValueError("Filesystem observations require the actual Linux native FS addon")
        for request in raw["keyedStoreRequests"]:
            if not set(request["request"]["env"]) <= KEYED_ENV:
                raise ValueError("Unexpected store environment")
    validate_memory_budget_observations(raw, value, native)
    if sdk_raw["kind"] != value["kind"] or not sdk_raw["calls"]:
        raise ValueError("Missing Python budget observations")
    calls = sdk_raw["calls"]
    if not is_apply:
        rows = []
        if len(calls) != len(value["cases"]):
            raise ValueError("Incomplete Python compact calls")
        for case_input, call in zip(value["cases"], calls, strict=True):
            if call["operation"] != "compact_memory_for_budget" or not _same_json(
                call["params"], case_input["params"]
            ):
                raise ValueError("Python helper received different input")
            result = (
                {"error": call["error"]}
                if "error" in call
                else {
                    "result": {
                        "compacted": call["result"]["compacted"],
                        "droppedDates": call["result"]["dropped_dates"],
                    }
                }
            )
            rows.append({"id": case_input["id"], **result})
        if not _same_json(sdk["cases"], rows):
            raise ValueError("Published Python helper result differs from captured return")
        return
    base = Path(sdk_raw["fixtureBase"])
    files = {item["path"]: bytes.fromhex(item["bytes"]) for item in sdk_raw["files"]}
    documents = []
    for name in dict.fromkeys([*value["files"], "MEMORY.md", "DREAMS.md"]):
        content = files.get(str(base / "workspace" / name))
        documents.append(
            {
                "path": name,
                "exists": content is not None,
                **(
                    {"bytes": content.hex(), "text": content.decode("utf-8", "replace")}
                    if content is not None
                    else {}
                ),
            }
        )
    recall = json.loads(files[calls[-2]["path"]])
    if not (
        _same_json(documents, sdk["documents"])
        and _same_json(map_get_fixture_paths(recall, str(base)), sdk["recall"])
        and _same_json(
            map_get_fixture_paths(sdk_raw["eventRecords"], str(base)), sdk["eventRecords"]
        )
    ):
        raise ValueError("Python public note, recall, or event differs from its captured state")
    final = calls[-1]
    if final["operation"] != "run_short_term_promotion" or not _same_json(
        final["candidates"], value["candidates"]
    ):
        raise ValueError("SDK did not run the selected candidates")
