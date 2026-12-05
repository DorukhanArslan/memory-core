"""Verify admission, UTF-8 accounting and persisted retries on the two public hosts."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from equivalence.flush_runtime import (
    NOW_MS, _context_event_bytes, _project_entry, build_flush_runtime_cases, run_flush_runtime,
)
from equivalence.targets.december_2026 import transcript_sources
from equivalence.targets.december_2026.seal import wire

FAMILY = "flush.trigger-usage"
RETRY_CONTROL = "december-flush-current-usage-retry"
VERSION = "v2026.12.3"
RESOLVER_SHA256 = "0b57ab05538ff09a83dc6159fb7e5e46c4188ee02fe567ce5e1a1ef6823d6e30"
OWNERS = {
    "agent-runner-memory-rPcxRjkM.mjs", "session-accessor-BizF2kjr.mjs",
    "session-transcript-readers-Dl-DYTb8.mjs", "session-manager-ChdoqWyX.mjs",
    "extensions/memory-core/index.js", "loader-runtime-load-58WR6Xz8.mjs",
}


def require(ok, message):
    if not ok:
        raise ValueError("December flush accounting: " + message)


def same(actual, expected, message):
    require(wire(actual) == wire(expected), message)


def registered_ids(point):
    return [case["id"] for case in build_flush_runtime_cases() if point in case["covers"]]


def retry_control():
    # Every original multi-retry example starts with the former counter version.
    # Exercise the current accounting epoch as an additional, uncredited history.
    case = next(c for c in build_flush_runtime_cases() if c["id"] == "flush-runtime-retry-exhaustion-and-next-cycle")
    case = deepcopy(case)
    case.update(id=RETRY_CONTROL, covers=[])
    case["input"]["entry"]["totalTokensVersion"] = 2
    return case


def worker_environment(home, package):
    return transcript_sources.worker_environment({"input": {"nowMs": NOW_MS}}, home, package)


def observe_sdk(case, temporary):
    folder = temporary / case["id"]
    public = run_flush_runtime(case["input"], evidence_directory=folder, openclaw_version=VERSION)
    return public, json.loads((folder / "python-raw.json").read_bytes())


def _check_native_step(step, observed, events, header, sentinel):
    result = step["result"]
    requests = step["directoryRequests"]
    require(len(requests) <= 1, "more than one file preparation in an attempt")
    for request in requests:
        same(request, {"directory": str(sentinel), "options": {"recursive": True},
                       "error": {"code": "EEXIST", "syscall": "mkdir", "path": str(sentinel)}},
             "flush failure did not come from actual target preparation")
    same(step["phases"], ["memory_flushing"] if requests else [], "real admission and preparation disagree")
    expected = {"outcome": result["outcome"], "preparationAttempts": len(requests), "triggered": bool(requests),
                "entry": _project_entry(result["sessionEntry"]), "persistedEntry": None, "transcriptByteSize": None}
    if header is None:
        require(step["persistedEntry"] is None and step["accounting"] is None and "reopenedEvents" not in step,
                "a process-only conversation reached the durable reader")
    else:
        require(step["closedBeforeRead"] is True, "the session database was not reopened")
        retained = step["reopenedEvents"]
        serialized = retained["json"]
        same(hashlib.sha256(serialized.encode()).hexdigest(), retained["sha256"], "reopened event bytes changed")
        same(json.loads(serialized), [header, *events], "the reopened ordered input events changed")
        same(retained["count"], len(events) + 1, "unexpected rows in the source transcript")
        expected.update(persistedEntry=_project_entry(step["persistedEntry"]), transcriptByteSize=step["accounting"]["byteSize"])
    same(observed, expected, "public native snapshot differs from the released owner")
    return result["sessionEntry"]


def _check_sdk_step(row, observed, events, private):
    same(row["sdkVersion"], VERSION, "SDK host profile changed")
    same(row["events"], events, "SDK did not receive the same transcript body")
    persisted = row["persistedJson"]
    require((persisted is None) == private, "SDK's on-disk state disagrees with session persistence")
    same(json.loads(persisted) if persisted is not None else None, row["persistedSession"],
         "SDK session differs from bytes reopened on disk")
    paths, errors = row["preparationPaths"], row["preparationErrors"]
    require(len(paths) == len(errors) <= 1, "a genuine SDK preparation attempt or error is missing")
    if paths:
        same(paths, ["memory/2026-05-03.md"], "SDK prepared another date or directory")
        same(errors, [{"type": "UnsafeMemoryPathError", "message": "memory is not a directory"}],
             "SDK file preparation failed for an unrelated reason")
    same(row["decision"]["should_flush"], bool(paths), "SDK admission did not produce the observed file call")
    session = row["session"]["entry"]
    expected = {"outcome": row["outcome"], "preparationAttempts": len(paths), "triggered": bool(paths),
                "entry": _project_entry(session),
                "persistedEntry": None if private else _project_entry(row["persistedSession"]["entry"]),
                "transcriptByteSize": None if private else _context_event_bytes(events)}
    same(observed, expected, "public SDK snapshot differs from its host call or durable state")
    return session


def validate_pair(case, native, sdk, sdk_raw, installed):
    public = native["result"]
    evidence = native["evidence"]
    raw = evidence["flushUsage"]
    workers = evidence["workers"]
    require(all("openclaw/dist/" + name in installed for name in OWNERS), "missing a released owner")
    require(bool(workers) and all(w["pid"] == raw["pid"] and w["nowMs"] == NOW_MS and w["entry"] in w["modules"]
                                and set(w["modules"]).issubset(installed) for w in workers), "worker ownership/clock changed")
    same([raw["caseId"], raw["registryOwner"], raw["resolverSha256"], raw["nowMs"]],
         [case["id"], "memory-core", RESOLVER_SHA256, NOW_MS], "release registry, clock or input changed")
    for product in (public, sdk["result"]):
        require(set(product) == {"provider", "snapshots"} and product["provider"] == "none",
                "unexpected provider or public envelope")
    data = case["input"]
    scope = raw["scope"]
    same([scope["agentId"], scope["sessionKey"]], ["main", data["sessionKey"]], "source conversation changed")
    store = Path(scope["storePath"])
    require(store.is_absolute() and store.parts[-5:] == ("state", "agents", "main", "sessions", "sessions.json"),
            "unexpected source session store")
    workspace = store.parents[4] / "workspace"
    key_private = data["sessionKey"] == "agent:main:dashboard:incognito-fixture"
    private = data["entry"].get("incognito") is True or key_private
    same([raw["processOnly"], raw["incognitoKey"]], [private, key_private], "session privacy mode changed")
    header = raw.get("transcriptHeader")
    if private:
        require(header is None, "a durable header was assigned to a process-only session")
    else:
        same([header["type"], header["version"], header["id"], header["cwd"]],
             ["session", 4, data["entry"]["sessionId"], str(workspace)], "release generated a different session header")
    drives = data.get("steps", [{}])
    same(raw["cliBackendRegistered"], any(d.get("isCli") for d in [data, *drives]), "CLI registration changed")
    native_entry = sdk_entry = data["entry"]
    events = data["events"]
    for drive, step, row, native_public, sdk_public in zip(
        drives, raw["steps"], sdk_raw, public["snapshots"], sdk["result"]["snapshots"], strict=True
    ):
        patch = drive.get("entryPatch", {})
        same(step["before"], {**native_entry, **patch}, "native retry did not use the returned state")
        same(row["before"], {**sdk_entry, **patch}, "SDK retry did not continue its persisted state")
        same(step["provider"], "codex-cli" if drive.get("isCli", data.get("isCli")) else "anthropic",
             "native attempt used the wrong execution path")
        events = drive.get("events", events)
        native_entry = _check_native_step(step, native_public, events, header, workspace / "memory")
        sdk_entry = _check_sdk_step(row, sdk_public, events, private)
    if case["id"] == RETRY_CONTROL:
        expected = ["failed", "failed", "exhausted", "skipped", "failed", "failed"]
        for product in (public, sdk["result"]):
            same([s["outcome"] for s in product["snapshots"]], expected, "current-epoch retry control did not exhaust and reopen")
