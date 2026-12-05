"""Reconcile search observations with the actual native and SDK envelopes."""
import json

from equivalence.harness import _same_json
from equivalence.search_contract import decode_search_tool_envelope, run_search_contract


def observe_sdk(case, temporary):
    directory = temporary / "sdk-search" / case["id"]
    output = run_search_contract(case["input"], evidence_directory=directory, openclaw_version="v2026.12.3")
    if case["operation"] == "search-contract":
        return output, None
    return output, json.loads((directory / "python-raw.json").read_bytes())


def validate_pair(case, native, sdk, evidence, sdk_rows):
    kind = case["input"]["kind"]
    if case["operation"] == "search-contract":
        return
    native_raw = evidence["diagnostic"]
    if kind != "tool":
        if not (_same_json({"provider": "none", **native_raw["result"]}, native)
                and len(sdk_rows) == 1 and _same_json(sdk_rows[0]["result"], sdk)):
            raise ValueError("Public tool definition or prepared arguments differ from the recorded call")
        return
    if not (native_raw["constructorExecuted"] and native_raw["provider"] == "none"
            and evidence["workers"] and native_raw["status"]["backend"] == "builtin"):
        raise ValueError("The fixture did not exercise the installed search manager and workers")
    for public, rows in ((native, native_raw["nativeEnvelopes"]), (sdk, sdk_rows)):
        if len(rows) != len(case["input"]["steps"]):
            raise ValueError("Missing search tool response")
        for index, (step, raw) in enumerate(zip(public["steps"], rows, strict=True)):
            if "result" in raw:
                observed = {"result": decode_search_tool_envelope(raw["result"])}
            else:
                observed = {"error": raw["error"]}
            if raw["index"] != index or not _same_json(step, observed):
                raise ValueError("Public search comparison differs from its actual tool envelope")
    if any(not row["constructorExecuted"] or row["provider"] != "none" for row in sdk_rows):
        raise ValueError("The SDK did not open the fixture search store")
