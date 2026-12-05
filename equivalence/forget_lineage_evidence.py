"""Bind this zero-credit baseline's observations to complete retained originals."""
import hashlib
import base64
import json
from pathlib import Path
import zlib

from equivalence.forget_lineage_profile import canonical


def _same(left, right):
    return canonical(left) == canonical(right)


def _bytes(record):
    data = bytes.fromhex(record["hex"])
    if len(data) != record["size"] or hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError("A retained physical byte record changed")
    return data


def physical_snapshot(captured):
    if captured.get("encoding") != "gzip-json-base64" or not 0 <= captured["uncompressedBytes"] <= 64 * 1024**2:
        raise ValueError("Unsupported or excessive lossless physical snapshot")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    decoded = decoder.decompress(base64.b64decode(captured["data"], validate=True), captured["uncompressedBytes"] + 1)
    if (not decoder.eof or decoder.unused_data or decoder.unconsumed_tail
            or len(decoded) != captured["uncompressedBytes"]
            or hashlib.sha256(decoded).hexdigest() != captured["sha256"]):
        raise ValueError("The complete compressed physical snapshot changed")
    return json.loads(decoded)


def validate_native(case, public, snapshots, evidence):
    if len(snapshots) != 1 or not isinstance(snapshots[0], dict):
        raise ValueError("One complete original forget/lineage capture is required")
    raw = snapshots[0]
    base = Path(raw["fixtureBase"])
    if (not base.is_absolute() or base.parent != Path(evidence)
            or not base.name.startswith("native-forget-lineage-")
            or not _same(raw["input"], case["input"]) or raw.get("closed") is not True):
        raise ValueError("The original capture lost its owned identity, exact input or completion")
    expected_clock = {"owner": "node:test", "apis": ["Date"], "nowMs": case["input"]["nowMs"],
                      "dateConstructorReplaced": True, "setTimeoutUnchanged": True, "performanceNowUnchanged": True}
    if raw["clock"] != expected_clock:
        raise ValueError("Only the explicit original Date fixture may control the clock")
    operations, observations = raw["operations"], public["observations"]
    if len(operations) != len(case["input"]["operations"]) or len(observations) != len(operations):
        raise ValueError("Every driven forget/lineage operation needs its complete observation")
    for request, captured, observed in zip(case["input"]["operations"], operations, observations, strict=True):
        if not _same(request, captured["operation"]) or not _same(captured["observed"], observed):
            raise ValueError("A public operation differs from the complete original observation")
        if request["op"] == "forget":
            if captured.get("originalWriteJsonUnchanged") is not True:
                raise ValueError("The original JSON report writer was replaced")
            stdout = _bytes(captured["stdout"])
            if stdout.decode("utf8") != captured["stdout"]["text"]:
                raise ValueError("The complete CLI stdout carrier changed")
            _bytes(captured["stderr"])
            if observed["report"] is not None and not _same(json.loads(stdout), observed["report"]):
                raise ValueError("The public report differs from the whole actual CLI JSON")
            if observed["error"] is not None and "returnValue" in captured:
                raise ValueError("The adapter failed after the original CLI returned; this is not a business mismatch")
    if len(raw["physical"]) != len(operations) + 1:
        raise ValueError("Every operation must retain its complete physical state")
    captures = [physical_snapshot(captured) for captured in raw["physical"]]
    for physical in captures:
        for root in (physical["fixture"], physical["state"]):
            for record in root["files"].values():
                _bytes(record)
        _bytes(physical["config"])
    return captures


def validate_sdk_receipt(case, public, raw):
    clock = raw["clock"]
    if (clock["requestedNowMs"] != case["input"]["nowMs"]
            or clock["actualNowMs"] != case["input"]["nowMs"]
            or clock["clockFunctionReplaced"] is not True or clock["originalClockRestored"] is not True):
        raise ValueError("The SDK host clock was not controlled and restored")
    if not _same(raw["input"], case["input"]) or len(raw["operations"]) != len(case["input"]["operations"]):
        raise ValueError("SDK evidence lost the exact common input or an operation")
    if not _same([row["observed"] for row in raw["operations"]], public["observations"]):
        raise ValueError("SDK results differ from their complete recorded observations")
    if len(raw["physical"]) != len(raw["operations"]) + 1:
        raise ValueError("SDK evidence omitted a physical state")


def validate_sdk(case, public, directory):
    directory = Path(directory).resolve()
    raw = json.loads((directory / "python-raw.json").read_text())
    validate_sdk_receipt(case, public, raw)
    for reference in raw["physical"]:
        path = Path(reference["path"]).resolve()
        if not path.is_relative_to(directory) or hashlib.sha256(path.read_bytes()).hexdigest() != reference["sha256"]:
            raise ValueError("An SDK physical capture escaped ownership or changed")
        for record in json.loads(path.read_text())["files"].values():
            _bytes(record)


def validate_december_owners(case, raw, installed):
    """Bind the actual released functions, CLI parameters and session writes to this fixture."""
    manifest = []
    for row in raw["codeOwners"]:
        module = "openclaw/" + row["modulePath"]
        checksum = hashlib.sha256(row["functionSource"].encode()).hexdigest()
        if installed.get(module) != row["compiledSha256"] or checksum != row["functionSourceSha256"]:
            raise ValueError("A forget owner differs from its loaded release asset")
        manifest.append([row[key] for key in ("name", "modulePath", "exportName", "functionName", "functionLength")]
                        + [checksum])
    expected_manifest = "62a873b8c9af56950bc7e70312ac018b7abe00154e7a730daf025e2987626de2"
    if case["operation"] == "forget-boundaries-runtime":
        # Four additional released exports perform corpus enumeration and batched admission.
        expected_manifest = "42f55aa4fcd72d1dc014cfa8c6037cfcb0a29af6cc12418f971075902739ed5f"

    if (raw["node"]["version"] != "v24.22.1" or hashlib.sha256(canonical(sorted(manifest))).hexdigest()
            != expected_manifest):
        raise ValueError("The December forget owner manifest or Node runtime changed")
    value = case["input"]
    calls = raw["calls"]
    sessions = value["sessions"]
    def recorded(name):
        return [row for row in calls if row["operation"] == name]
    if ([c["operation"] for c in calls[-2:]] != ["closeOpenClawAgentDatabasesAsync", "closeOpenClawStateDatabaseAsync"]
            or any("error" in row for row in calls)
            or [r["arguments"] for r in recorded("setRuntimeConfigSnapshot")] != [[raw["config"]]]
            or [r["arguments"] for r in recorded("recordMemoryEntryOrigins")] != [
                [{"agentId": value["agentId"], "origins": value["origins"]}]]
            or raw["config"]["agents"].get("entries") != {value["agentId"]: {"workspace": raw["workspace"]}}):
        raise ValueError("The forget owner did not use the actual configuration, lineage or database lifetime")
    for session, write, read, export in zip(
        sessions, recorded("withTranscriptWriteSequence.replaceEvents"),
        recorded("loadTranscriptEventsSync"), recorded("exportActualTranscript"), strict=True,
    ):
        scope = {key: session[key] for key in ("agentId", "sessionId", "sessionKey")}
        session_dir = Path(raw["stateDirectory"]) / "agents" / session["agentId"] / "sessions"
        scope["storePath"] = str(session_dir / "sessions.json")
        events = [{"type": "session", "id": session["sessionId"]},
                  *({"type": "message", "message": message} for message in session["messages"])]
        if (write["arguments"] != [scope, events] or read["arguments"] != [scope]
                or read["returnValue"] != {"type": "object", "value": events}
                or export["scope"] != scope or export["events"] != events
                or export["filename"] != str(session_dir / (session["sessionId"] + ".jsonl"))):
            raise ValueError("The actual transcript write, read or export differs from its frozen session")
    for operation, row in zip(value["operations"], raw["operations"], strict=True):
        if operation["op"] != "forget":
            continue
        opts = {"agent": value["agentId"], "session": operation["sessionIds"], "json": True}
        if "dryRun" in operation:
            opts["dryRun"] = operation["dryRun"]
        if not _same(row["arguments"], opts):
            raise ValueError("The actual December forget CLI arguments changed")
