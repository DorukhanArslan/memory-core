"""Bind the measured path components and private manager calls to the frozen requests."""
import json
from pathlib import Path

from equivalence.exact_path_priority import run_exact_path_priority
from equivalence.harness import _same_json

MANAGER = "dist/extensions/memory-core/manager-runtime.js"
SEARCH = "extensions/memory-core/src/memory/manager-search.ts"
QUERY = "extensions/memory-core/src/memory/keyword-query.ts"
HYBRID = "extensions/memory-core/src/memory/hybrid.ts"


CONTROL_ID = "december-full-filename-precedes-body-fallback"
REQUIREMENT = "retrieval.exact-path-priority"


def public_search_control():
    return {
        "id": CONTROL_ID, "operation": "search-contract-runtime", "requirement": "tools.search-contract",
        "covers": [], "driverScope": "Search the indexed notes through the public provider-none memory tool.",
        "normalizationPolicy": "Decode both complete tool envelopes and compare every result and score.",
        "input": {
            "kind": "tool", "mtimeMs": 1745100000000, "nowMs": 1745200000000,
            "files": {
                "memory/kitaplar.md": "Shelf inventory lists three novels.\n",
                "memory/other.md": "The word kitaplar appears in this note.\n",
            },
            "steps": [{"params": {"query": query, "minScore": 0, "maxResults": 3}}
                      for query in ("memory/kitaplar.md", "kitaplar", "inventory missing")],
        },
    }


def validate_public_search(case, native, sdk):
    if not _same_json(case, public_search_control()):
        raise ValueError("The mandatory December public path search fixture changed")
    expected = [["memory/kitaplar.md"], ["memory/kitaplar.md", "memory/other.md"], ["memory/kitaplar.md"]]
    for result in (native, sdk):
        rows = [[hit["path"] for hit in step["result"]["details"]["results"]] for step in result["steps"]]
        if rows != expected:
            raise ValueError("The public search lost exact filename precision or empty-pool fallback")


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
