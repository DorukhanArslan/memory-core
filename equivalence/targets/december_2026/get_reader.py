"""Observe the SDK read operation and reconcile each side's complete filesystem and tool evidence."""

import json
from pathlib import Path

from equivalence.get_contract import run_get_contract


def observe_sdk(case, temporary):
    """Return the December SDK value and the actual factory envelopes when present."""
    if case["input"].get("readRace"):
        raise ValueError("Unsupported file read operation in this release measurement")
    directory = Path(temporary) / "sdk-read" / case["id"]
    result = run_get_contract(
        case["input"], evidence_directory=directory, openclaw_version="v2026.12.3"
    )
    if case["operation"] == "get-contract":
        return result, None
    return result, json.loads((directory / "python-raw.json").read_bytes())


def validate_pair(case, native, sdk, native_raw, sdk_raw):
    from equivalence.get_contract import map_get_fixture_paths
    from equivalence.get_fixture_filesystem import (
        validate_get_filesystem_observation,
        validate_python_get_filesystem_evidence,
    )
    from equivalence.search_contract import decode_search_tool_envelope, _same_json

    if case["operation"] == "get-contract":
        if native_raw is not None or sdk_raw is not None:
            raise ValueError("Unexpected tool envelope in original source operation")
        return
    inputs = case["input"]
    if inputs["kind"] == "definition":
        if not (
            _same_json(native["definition"], native_raw["definition"])
            and _same_json(sdk, sdk_raw[0]["result"])
        ):
            raise ValueError("The tool definition differs from the actual factory")
        return
    for public, raw, side in ((native, native_raw, "native"), (sdk, sdk_raw, "sdk")):
        rows = raw["nativeEnvelopes"] if side == "native" else [r for r in raw if "index" in r]
        if len(rows) != len(inputs["steps"]) or len(rows) != len(public["steps"]):
            raise ValueError("Missing raw or public tool operation")
        for index, (retained, observed) in enumerate(zip(rows, public["steps"], strict=True)):
            if retained["index"] != index or len({"result", "error"}.intersection(retained)) != 1:
                raise ValueError("Missing or out-of-order tool envelope")
            decoded = (
                {"error": retained["error"]}
                if "error" in retained
                else {"result": decode_search_tool_envelope(retained["result"])}
            )
            if inputs.get("normalizeFixturePaths"):
                base = raw if side == "native" else retained
                decoded = map_get_fixture_paths(
                    decoded, base["fixtureBase"], fixture_home=base.get("fixtureHome")
                )
            if not _same_json(decoded, observed):
                raise ValueError(f"Original {side} envelope differs: {case['id']} at step {index}")
        requests = raw["requests"] if side == "native" else rows[-1]["requests"]
        if inputs.get("normalizeFixturePaths"):
            header = raw if side == "native" else rows[0]
            requests = map_get_fixture_paths(
                requests, header["fixtureBase"], fixture_home=header.get("fixtureHome")
            )
        if not _same_json(requests, public["requests"]):
            raise ValueError("Provider request log differs from the public observation")
    if inputs.get("observeFilesystem"):
        validate_get_filesystem_observation(
            native_raw["filesystem"],
            native["filesystem"],
            native_raw["fixtureBase"],
            fixture_home=native_raw.get("fixtureHome"),
        )
        validate_python_get_filesystem_evidence(sdk_raw, inputs, sdk)
