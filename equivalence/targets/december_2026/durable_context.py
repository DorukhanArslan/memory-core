"""Three independent process observations per durable history on the December release."""
import hashlib
import json
from pathlib import Path

from equivalence.durable_session_codec import map_durable_session_identities
from equivalence.durable_session_evidence import validate_durable_session_raw
from equivalence.durable_sessions import run_durable_sessions
from equivalence.get_contract import map_get_fixture_paths
from equivalence.harness import ROOT
from equivalence.search_contract import _same_json
from equivalence.targets.december_2026 import transcript_sources

VERSION = "v2026.12.3"
COORDINATOR = "equivalence/targets/december_2026/native.mjs"
HELPER_OWNERS = {
    "dist/process/spawn-broker/worker.js": "dist/host-CAih438Y.mjs",
    "dist/infra/sqlite-integrity.worker.js": "dist/openclaw-agent-db-maintenance-C-3IdLNs.mjs",
}
OWNER_GROUPS = {
    "phase": {"dist/extensions/memory-core/manager-runtime.js", "dist/session-accessor-BizF2kjr.mjs",
              "dist/session-accessor.sqlite-read-BNUY1WKS.mjs", "dist/session-files-B0nBqZZN.mjs",
              "dist/session-Bg6UMMEP.mjs", "dist/messages-6waUx54i.mjs", "dist/transcript-tree-Dwc2Zlw1.mjs",
              "dist/transcript-visible-events-Dpm7lf-S.mjs", "dist/session-accessor.sqlite-transcript-state-CrfyXCXE.mjs"},
    "projection": {"dist/store-entry-shape-BjnTkpK9.mjs", "dist/session-accessor.sqlite-status-CFOoNTIa.mjs",
                   "dist/session-entry-projection-Bw3AFwi4.mjs", "dist/session-accessor.sqlite-entry-store-BEdTVa1o.mjs"},
    "rotation": {"dist/session-entry-patch-operation-BW2ccGT-.mjs", "dist/session-accessor.sqlite-transcript-write-B1OF3GjY.mjs"},
    "ranking": {"dist/memory-search-CWu0dLu_.mjs"},
    "append": {"dist/session-accessor.sqlite-transcript-write-B1OF3GjY.mjs",
               "dist/session-accessor.sqlite-transcript-write-guard-CtIWBb1Y.mjs",
               "dist/session-accessor.sqlite-transcript-header-8tZhmta6.mjs", "dist/transcript-header-CDC-8D8h.mjs",
               "dist/session-accessor.sqlite-transcript-anchor-VOnDkA10.mjs", "dist/session-accessor.sqlite-transcript-store-C04Cah9r.mjs"},
    "worker": {"dist/extensions/memory-core/memory-index.worker.js", "dist/manager-index.worker-BfVMy1iN.mjs"},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def worker_environment(case, home, package):
    env = transcript_sources.worker_environment(case, home, package, freeze_date=False)
    env["NODE_OPTIONS"] = "--import=" + Path(__file__).with_name("durable-trace.mjs").as_uri() + " " + env["NODE_OPTIONS"]
    return env


def verify_native(case, row, raw, home, package, traces, workers):
    phases = raw["phases"]
    now = {v["pid"]: v["request"]["phase"].get("nowMs", case["input"]["nowMs"]) for v in phases}
    require(all(w["pid"] in now and w["nowMs"] == now[w["pid"]] for w in workers),
            "A durable SQLite or index worker used a different process or wall time")
    worker_imports = [{"pid": w["pid"], "threadId": w["threadId"], "path": p.removeprefix("openclaw/")}
                      for w in workers for p in w["modules"] if p.startswith("openclaw/")]
    validate_durable_session_raw(
        row, case, [raw], home, runtime_root=str(package),
        bootstrap=traces, process_parents={t["pid"]: t["ppid"] for t in traces},
        release_by_pid={t["pid"]: set(t["release"]) for t in traces},
        local_by_pid={t["pid"]: {str(ROOT / p) for p in t["local"]} for t in traces},
        worker_imports=worker_imports, openclaw_version=VERSION,
    )


def collect_native(case, batch, home, package):
    row, = batch["rows"]
    if not row["ok"]:
        return
    raw, = json.loads((home / "native-raw.json").read_bytes())
    _, workers, _ = transcript_sources.collect_workers(batch, home, package)
    required = set.union(*OWNER_GROUPS.values(), set(HELPER_OWNERS), set(HELPER_OWNERS.values()),
                         {"dist/session-actor-memory-owner-B8dUuWja.mjs"})
    traces = []
    for trace in sorted((home / "traces").glob("process-*.jsonl")):
        content = trace.read_bytes()
        header, *modules = [json.loads(line) for line in content.splitlines()]
        require(trace.name == f'process-{header["pid"]}.jsonl', "Wrong durable process trace identity")
        local, release = [], []
        for module in modules:
            name, sha = module["path"], module["sha256"]
            if module["kind"] == "package":
                require(batch["installed"].setdefault(name, sha) == sha, "Durable release module changed: " + name)
                if name.startswith("openclaw/") and name.removeprefix("openclaw/") in required:
                    release.append(name.removeprefix("openclaw/"))
            else:
                require(module["kind"] == "local" and (ROOT / name).resolve().is_relative_to(ROOT)
                        and hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == sha,
                        "Durable adapter module changed: " + name)
                if name not in {"equivalence/targets/december_2026/durable-trace.mjs",
                                "equivalence/targets/december_2026/transcript-worker.mjs"}:
                    local.append(name)
        traces.append({**header, "local": sorted(local), "release": sorted(release),
                       "traceSha256": hashlib.sha256(content).hexdigest()})
    require(len({t["pid"] for t in traces}) == len(traces), "Duplicate native process")
    verify_native(case, row, raw, home, package, traces, workers)
    row["evidence"].update(diagnostic=raw, processes=traces, workers=workers)


def observe_sdk(case, temporary):
    directory = temporary / case["id"]
    result = run_durable_sessions(case["input"], evidence_directory=directory, openclaw_version=VERSION)
    raw, = json.loads((directory / "python-raw.json").read_bytes())
    return result, raw


def check_storage_lifetime(case, observations):
    # These independent disk and public reads must agree on retention across process death.
    seeds = case["input"]["phases"][0]["sessions"]
    for seed in seeds:
        if "events" not in seed:
            continue
        key = seed.get("sessionKey", case["input"]["sessionKey"])
        session_id = seed["entry"]["sessionId"]
        if ":incognito-" in key:
            for i, raw in enumerate(observations):
                snapshot = raw["snapshot"]
                physical = [snapshot["sessionSql"], snapshot["fullSql"], snapshot["catalog"], snapshot["admitted"]]
                require(all(session_id not in json.dumps(item) and key not in json.dumps(item) for item in physical),
                        "An incognito session appeared in durable SQL or index admission")
                read, = [r for r in snapshot["identityReads"] if r["id"] == "process-private"]
                if i == 0:
                    require(read["entry"]["incognito"] is True and _same_json(read["events"], seed["events"]),
                            "Private raw events must exist within their own process")
                else:
                    require("entry" not in read and read["events"] == [] and read["modelMessages"] == [],
                            "Private session survived its process")
        elif session_id != case["input"]["sessionId"]:
            for raw in observations:
                snapshot = raw["snapshot"]
                read, = [r for r in snapshot["identityReads"] if r["id"] == "retained"]
                require(_same_json(read["events"], seed["events"]) and
                        any(item["sessionId"] == session_id for item in snapshot["catalog"]),
                        "The supplied retained transcript or its catalog membership was lost")


def validate_pair(case, native, sdk, native_evidence, sdk_raw):
    native_raw = native_evidence["diagnostic"]
    home = Path(native_raw["fixtureBase"]).parent
    package = Path(native_raw["phases"][0]["request"]["runtimeRoot"])
    verify_native(case, {"ok": True, "result": native}, native_raw, home, package,
                  native_evidence["processes"], native_evidence["workers"])

    root = Path(sdk_raw["fixtureBase"])
    identity = {k: v for k, v in case["input"].items() if k != "phases"}
    records = sdk_raw["phases"]
    require(root.name.startswith("python-durable-session-") and len(records) == 3 and
            len({sdk_raw["coordinatorPid"], *(r["pid"] for r in records)}) == 4, "SDK needs three fresh children")
    snapshots, paths = [], []
    previous_exit = -1
    for phase, record in zip(case["input"]["phases"], records, strict=True):
        raw = record["raw"]
        request = {"input": identity, "phase": phase, "directory": str(root)}
        require(record["pid"] == raw["pid"] and raw["ppid"] == sdk_raw["coordinatorPid"]
                and raw["implementationRoot"] == str(ROOT) and record["exit"] == {"code": 0, "signal": None}
                and record["label"] == raw["label"] == phase["label"]
                and previous_exit <= int(record["startedAtNs"]) < int(record["finishedAtNs"]),
                "SDK durable child identity, lineage or lifetime changed")
        previous_exit = int(record["finishedAtNs"])
        require(_same_json(request, raw["request"]) and _same_json(request, record["request"])
                and _same_json(json.loads(record["requestJson"]), request)
                and record["requestSha256"] == hashlib.sha256(record["requestJson"].encode()).hexdigest(),
                "SDK durable child received something beyond its original phase")
        output = json.loads(record["stdout"])
        snap = raw["snapshot"]
        public = {k: v for k, v in snap.items() if k not in {"sessionSql", "fullSql"}}
        require(_same_json(output["raw"], raw) and _same_json(output["result"], map_get_fixture_paths(public, root))
                and len(raw["sessionWrites"]) == len(phase.get("sessions", []))
                and len(raw["appendWrites"]) == len(phase.get("appendMessages", []))
                and raw["syncRequest"] == {"force": phase["label"] != "verify"}
                and snap["sessionSql"] and snap["fullSql"]["chunks"] and snap["fullSql"]["sources"],
                "SDK durable public snapshot differs from its actual persisted reads and writes")
        snapshots.append(output["result"])
        paths.append(map_get_fixture_paths(raw["storePaths"]["databasePath"], root))
    check_storage_lifetime(case, [r["raw"] for r in native_raw["phases"]])
    check_storage_lifetime(case, [r["raw"] for r in records])
    require(_same_json(sdk, {"provider": "none", "phases": map_durable_session_identities(snapshots, paths)}),
            "SDK final result changed after the three independent observations")
