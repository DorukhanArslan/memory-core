"""Bind each December repair to its package exports, live state worker, SQLite backups and SDK files."""

from hashlib import sha256
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from equivalence import recovery_artifact_evidence as physical
from equivalence.dream_light_evidence import require, same
from equivalence.recovery_artifact_sdk import run_sdk
from equivalence.targets.december_2026 import transcript_sources

VERSION = "v2026.12.3"
MANIFEST = json.loads(Path(__file__).with_name("recovery-artifact-owners.json").read_bytes())
MODULES = MANIFEST["modules"]
PLUGIN = "dist/extensions/memory-core/index.js"
SQLITE_WORKER = "dist/infra/sqlite-store.worker.js"
WORKER_MODULES = {SQLITE_WORKER, "dist/state/openclaw-state.worker.js", "dist/plugin-state.worker-CFq6_47F.mjs"}
CAPTURE = re.compile(r"[a-f0-9-]{36}/captures/openclaw-plugin-build-[\w-]+/package-0/node_modules/(dist/.+)")
RECALL_OPERATION = "openclaw/dist/extensions/memory-core/recall-operation-api.js"
RECALL_OPERATION_SHA = "272c55985bb0a24fe2ab156cab6377602fc086c7c5f5a49e16219cceb9938914"


def worker_environment(case, home, package):
    return {**transcript_sources.worker_environment(case, home, package), "DEC3_RECOVERY_CAPTURE": "1"}


def _owner(record):
    module, alias, function, digest = record
    return {"module": module, "alias": alias, "name": function,
            "sourceSha256": digest, "artifactSha256": MODULES[module]}


def verify_owners(raw, chosen, loaded):
    root = Path(raw["root"])
    require(root.is_absolute() and root.name.startswith("native-recovery-")
            and raw["workspace"] == str(root / "workspace"), "Wrong December repair workspace")
    same(raw["env"], {"OPENCLAW_STATE_DIR": str(root / "state"), "OPENCLAW_HOME": str(root),
                      "OPENCLAW_CONFIG_PATH": str(root / "openclaw.json")}, "Wrong December repair profile")
    require(raw["openclawVersion"] == VERSION and all(raw[k] is True for k in
            ("storeClosed", "clockRestored", "configCleared")), "December repair did not close its owned runtime")
    names = ("setRuntime", "createPluginStateKeyedStore", "closeOpenClawStateDatabaseAsync",
             "writeMemoryCoreWorkspaceEntries", "readShortTermStore", *chosen)
    same(raw["owners"], [_owner(MANIFEST["exports"][name]) for name in names],
         "Wrong December repair export, function body, or registration order")
    authorities = [_owner(record) for record in MANIFEST["authorities"]
                   if not record[2].startswith(("audit", "repair")) or record[2] in chosen]
    def identity(owner):
        return owner["module"], owner["alias"]
    same(sorted(raw["authorityOwners"], key=identity), sorted(authorities, key=identity),
         "Wrong plugin registration or underlying repair export")
    for path, checksum in MODULES.items():
        require(loaded.get("openclaw/" + path) == checksum, "Missing December repair module " + path)


def _workers(case, raw, workers, installed):
    pid = raw["pid"]
    require(type(pid) is int and pid > 0 and workers
            and len({w["threadId"] for w in workers}) == len(workers), "Missing independent repair workers")
    capture_root = Path(raw["env"]["OPENCLAW_STATE_DIR"]) / "tmp" / "plugin-captures"
    recall_worker = False
    for w in workers:
        require(w["pid"] == pid and w["nowMs"] == case["input"]["nowMs"]
                and w["threadId"] > 0 and w["entry"] in w["modules"] and set(w["modules"]) <= installed.keys(),
                "December repair worker process, evaluated modules, or clock differs")
        for capture in w["capturedModules"]:
            path = Path(capture["capturedPath"])
            require(path.is_absolute() and path.is_relative_to(capture_root) and ".." not in path.parts,
                    "Registered state operation escaped its own plugin capture")
            location = CAPTURE.fullmatch(path.relative_to(capture_root).as_posix())
            module = capture["path"]
            require(location and module == "openclaw/" + location[1] and module in w["modules"]
                    and installed[module] == capture["sha256"], "Worker module did not match the compiled release")
            if (module == RECALL_OPERATION and capture["sha256"] == RECALL_OPERATION_SHA
                    and w["entry"] == "openclaw/" + SQLITE_WORKER
                    and all("openclaw/" + owner in w["modules"] for owner in WORKER_MODULES)):
                recall_worker = True
    if case["id"] == "recovery-artifact-dangling-derived-signals":
        require(recall_worker, "No authenticated SQLite worker ran the registered recall operation")
    required = {"openclaw/" + path for path in WORKER_MODULES}
    require(any(w["entry"] == "openclaw/" + SQLITE_WORKER and required <= set(w["modules"]) for w in workers),
            "No SQLite worker actually evaluated the memory plugin state backend")


def collect_native(case, batch, home, package, checkout):
    row, = batch["rows"]
    if not row["ok"]:
        return
    raw, = json.loads((home / "native-raw.json").read_bytes())
    plugin = {"id": "memory-core", "status": "loaded", "source": str(package.resolve() / PLUGIN)}
    same(raw["plugin"], plugin, "Repair used another registered plugin")
    # The batch has exactly one case and one native process. Capture the main module
    # observations before adding worker modules to the common archive-verification ledger.
    main = {p: batch["installed"][p] for module in MODULES.keys() - WORKER_MODULES
            if (p := "openclaw/" + module) in batch["installed"]}
    _, workers, _ = transcript_sources.collect_workers(batch, home, package, expected_now=case["input"]["nowMs"])
    for worker in workers:
        trace = home / "traces" / f"worker-{worker['pid']}-{worker['threadId']}.jsonl"
        data = trace.read_bytes()
        require(sha256(data).hexdigest() == worker["traceSha256"], "Repair worker trace changed")
        modules = map(json.loads, data.splitlines()[1:])
        worker["capturedModules"] = [m for m in modules if "capturedPath" in m]
    _workers(case, raw, workers, batch["installed"])
    physical.validate_native(case, row["result"], [raw], home, batch["installed"], openclaw_version=VERSION)
    # These four versioned TS files document the published implementation. The
    # evaluated release modules have their own per-process receipt above.
    sources = {name: sha256((checkout / name).read_bytes()).hexdigest() for name in MANIFEST["referenceSources"]}
    same(sources, MANIFEST["referenceSources"], "December recovery reference source changed")
    row["evidence"].update(diagnostic=raw, workers=workers, mainModules=main, sourceReferences=sources)


def observe_sdk(case, temporary):
    directory = temporary / case["id"]
    result = run_sdk(case["input"], evidence_directory=directory, openclaw_version=VERSION)
    raw, = json.loads((directory / "python-raw.json").read_bytes())
    require(raw["openclawVersion"] == VERSION, "The SDK did not select the December target")
    physical.validate_sdk(case, result, [raw], directory)
    return result, raw


def validate_pair(case, native, sdk, evidence, sdk_raw, packet):
    raw = evidence["diagnostic"]
    same(evidence["sourceReferences"], MANIFEST["referenceSources"], "Wrong December recovery reference sources")
    same(evidence["mainModules"], {"openclaw/" + m: MODULES[m] for m in MODULES.keys() - WORKER_MODULES},
         "Release modules were not observed by this repair process")
    _workers(case, raw, evidence["workers"], packet["installed"])
    require(raw["plugin"]["id"] == "memory-core" and raw["plugin"]["status"] == "loaded"
            and raw["plugin"]["source"].endswith("/openclaw/" + PLUGIN), "Repair lost its registered plugin")
    require(sdk_raw["openclawVersion"] == VERSION, "The SDK target changed")
    # The original disposable roots may have gone. Reopen only the retained physical
    # bytes here, using the same validation as the live source and SQLite checks.
    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        for name, capture in (("native-raw.json", raw), ("python-raw.json", sdk_raw)):
            (directory / name).write_text(json.dumps([capture], separators=(",", ":")), encoding="utf-8")
        physical.validate_native(case, native, [raw], directory, packet["installed"], archived=True,
                                 openclaw_version=VERSION)
        physical.validate_sdk(case, sdk, [sdk_raw], directory, archived=True)
