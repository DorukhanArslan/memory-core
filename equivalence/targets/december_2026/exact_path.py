"""Bind the measured path components and private manager calls to the frozen requests."""
import json
from pathlib import Path

from equivalence.exact_path_priority import run_exact_path_priority
from equivalence.harness import _same_json

MANAGER = "dist/extensions/memory-core/manager-runtime.js"
SEARCH = "extensions/memory-core/src/memory/manager-search.ts"
QUERY = "extensions/memory-core/src/memory/keyword-query.ts"
HYBRID = "extensions/memory-core/src/memory/hybrid.ts"


def observe_sdk(case, temporary):
    directory = Path(temporary) / "sdk-path-priority" / case["id"]
    result = run_exact_path_priority(
        case["input"], evidence_directory=directory, openclaw_version="v2026.12.3",
    )
    if case["operation"] == "exact-path-runtime":
        return result, json.loads((directory / "python-raw.json").read_bytes())
    return result, None


def validate_pair(case, native, sdk, evidence, sdk_raw, packet):
    value = case["input"]
    if case["operation"] == "exact-path-priority":
        required = {SEARCH}
        if value["kind"] != "matcher":
            required.add(QUERY)
        if value["kind"] == "pipeline":
            required.add(HYBRID)
        if set(evidence["sourceImports"]) != required or not required <= packet["sources"].keys():
            raise ValueError("Missing exact-path source owner")
        return
    raw = evidence["diagnostic"]
    expected = ["constructed", "merged", "limited"] if value["kind"] == "merge-limit" else ["constructed", "limited"]
    if not (
        raw["owner"] == MANAGER
        and "openclaw/" + MANAGER in packet["installed"]
        and raw["constructorExecuted"] is False
        and raw["provider"] == native["provider"] == sdk["provider"] == "none"
        and raw["kind"] == value["kind"]
        and _same_json(raw["input"], value)
        and _same_json(raw["rows"], native["rows"])
        and [item["phase"] for item in sdk_raw] == expected
        and _same_json(sdk_raw[-1]["rows"], sdk["rows"])
    ):
        raise ValueError("Keyword merge or limit differs from its original operation receipt")
