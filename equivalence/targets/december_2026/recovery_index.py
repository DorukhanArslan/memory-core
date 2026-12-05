"""Validate the released reader, committed databases and two full index repairs."""
import json
import re
from pathlib import Path
import tempfile

from equivalence.recovery_index_evidence import need, validate, validate_sdk
from equivalence.recovery_index_repair import run_recovery_index_repair
from equivalence.targets.december_2026.transcript_sources import collect_workers, worker_environment

VERSION = "v2026.12.3"
NODE = {
    "nodeVersion": "v24.22.1", "icuVersion": "78.3", "unicodeVersion": "17.0",
    "sha256": "e32e2d16081cf644f88392934288086e7662529d0d43277c34f7aad2207cfafb",
}
# Real methods observed on the pinned package's CLI memory manager.
METHODS = {
    "get": "e045660413460307f0653adb0bf9a257d90ca20d857a9dfd9ed3d2ea1f6a65eb",
    "markMemoryWatchDirty": "0202694d903ffcd2035a3addb59e50bae3d52adc33bd5b804a7f1be0540e9089",
    "sync": "dc40f8d39c59d08b40bedd833a77310c48a4fe89016402ae8fd6d9067220081a",
    "close": "56f58e1558634607b09c6fa5d20384ea8034ea4c3e78cd032c3ee7f23624fa9a",
    "status": "87c118b16c5d699ddf00b22928c2d7b33e9238b1287603e1f2d8d7289f5b75e8",
}
MAIN_OWNERS = {
    "openclaw/dist/extensions/memory-core/manager-runtime.js",
    "openclaw/dist/plugin-sdk/memory-core-host-engine-storage.js",
    "openclaw/dist/plugin-sdk/runtime-config-snapshot.js",
}
WORKER_OWNERS = {
    "openclaw/dist/extensions/memory-core/memory-index.worker.js": "openclaw/dist/manager-index.worker-BfVMy1iN.mjs",
    "openclaw/dist/infra/sqlite-store.worker.js": "openclaw/dist/manager-publication.worker-C_02LFum.mjs",
}


def validate_authority(raw, workspace):
    runtime = raw["runtime"]
    need(isinstance(runtime, dict) and set(runtime) == {"execPath", *NODE}
         and Path(runtime["execPath"]).is_absolute() and all(runtime[k] == v for k, v in NODE.items()),
         "December Node, ICU or Unicode authority")
    agents = raw["config"]["agents"]
    need(raw["owners"] == METHODS and agents["ownership"] == "explicit"
         and agents["entries"]["main"]["workspace"] == agents["defaults"]["workspace"] == str(workspace),
         "December manager owner/config")


def _validate_loaded(case, evidence, installed):
    raw, = evidence["diagnostic"]
    main = evidence["mainOwners"]
    need(set(main) == MAIN_OWNERS and all(installed.get(name) == digest for name, digest in main.items()),
         "December main release owners differ from the package seal")
    workers = evidence["workers"]
    need(workers and len({w["threadId"] for w in workers}) == len(workers), "missing or repeated repair workers")
    for worker in workers:
        need(worker["pid"] == raw["pid"] and worker["nowMs"] == case["input"]["nowMs"]
             and worker["entry"] in worker["modules"] and set(worker["modules"]) <= installed.keys()
             and re.fullmatch(r"[0-9a-f]{64}", worker["traceSha256"]), "December repair worker authority")
    for entry, implementation in WORKER_OWNERS.items():
        need(any(w["entry"] == entry and implementation in w["modules"] for w in workers),
             "missing December index writer or publication worker")


def collect_native(case, batch, home, package, _checkout=None):
    row, = batch["rows"]
    if not row["ok"]:
        return
    need(MAIN_OWNERS <= batch["installed"].keys(), "December release manager was not loaded by the main process")
    raw, = row["evidence"]["diagnostic"]
    _, workers, _ = collect_workers(batch, home, package, expected_now=case["input"]["nowMs"])
    row["evidence"].update(workers=workers, mainOwners={name: batch["installed"][name] for name in sorted(MAIN_OWNERS)})
    _validate_loaded(case, row["evidence"], batch["installed"])
    validate(case, row["result"], [raw], home, native=True, archived=False, openclaw_version=VERSION)


def observe_sdk(case, temporary):
    directory = temporary / case["id"]
    result = run_recovery_index_repair(case["input"], evidence_directory=directory, openclaw_version=VERSION)
    snapshots = json.loads((directory / "python-raw.json").read_bytes())
    validate_sdk(case, result, snapshots, directory)
    raw, = snapshots
    return result, raw


def validate_pair(case, native_result, sdk_result, evidence, sdk_raw, packet):
    _validate_loaded(case, evidence, packet["installed"])
    native_snapshots = evidence["diagnostic"]
    # Archived replay can use solely the compact wire records and their sealed stage
    # images. Recheck both physical projections before comparing their public results.
    with tempfile.TemporaryDirectory(prefix="december-index-repair-review-") as temporary:
        directory = Path(temporary)
        for name, rows in (("native", native_snapshots), ("python", [sdk_raw])):
            (directory / (name + "-raw.json")).write_text(json.dumps(rows, separators=(",", ":")))
        validate(case, native_result, native_snapshots, directory, native=True, archived=True, openclaw_version=VERSION)
        validate_sdk(case, sdk_result, [sdk_raw], directory, archived=True)


__all__ = ["collect_native", "observe_sdk", "validate_pair", "worker_environment"]
