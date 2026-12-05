"""Bind December's seven light sweeps to plugin storage, SQLite snapshots, events and SDK files."""

import json
from pathlib import Path

from equivalence.dream_light import RECALL, SIGNALS
from equivalence.dream_light_evidence import require, same, validate_dream_light_native
from equivalence.dream_light_sdk import run_sdk
from equivalence.dream_light_sdk_evidence import validate_sdk
from equivalence.search_contract import _same_json
from equivalence.targets.december_2026 import transcript_sources


OWNERS = json.loads(Path(__file__).with_name("dreaming-light-owners.json").read_bytes())
VERSION = "v2026.12.3"


def verify_owners(raw, value, loaded):
    expected = dict(OWNERS)
    if RECALL not in value["files"]:
        del expected["writeStore"]
    if SIGNALS not in value["files"]:
        del expected["writePhaseSignalStore"]
    actual = {owner["name"]: {k: v for k, v in owner.items() if k != "name"} for owner in raw["owners"]}
    require(len(actual) == len(raw["owners"]), "Duplicated native dreaming owner")
    same(actual, expected, "December dreaming owner identity changed")
    for owner in expected.values():
        require(loaded.get(("node_modules/openclaw", owner["relative"]), {}).get("sha256") == owner["artifactSha256"],
                "Missing authenticated release dreaming owner " + owner["relative"])


def worker_environment(case, home, package):
    now = case["input"]["operations"][0]["nowMs"]
    return transcript_sources.worker_environment({"input": {"nowMs": now}}, home, package)


def collect_native(case, batch, home, package):
    row, = batch["rows"]
    if not row["ok"]:
        return
    raw, = json.loads((home / "native-raw.json").read_bytes())
    now = case["input"]["operations"][0]["nowMs"]
    pids, workers, _ = transcript_sources.collect_workers(batch, home, package, expected_now=now)
    require(pids == {raw["pid"]} and any(worker["entry"] == "openclaw/dist/infra/sqlite-store.worker.js"
            for worker in workers), "Missing genuine SQLite worker for light dreaming")
    loaded = {("node_modules/openclaw", p.removeprefix("openclaw/")): {"sha256": sha}
              for p, sha in batch["installed"].items() if p.startswith("openclaw/")}
    validate_dream_light_native(case, row["result"], [raw], home, loaded, openclaw_version=VERSION)
    row["evidence"].update(diagnostic=raw, workers=workers)


def observe_sdk(case, temporary):
    directory = temporary / case["id"]
    result = run_sdk(case, directory, openclaw_version=VERSION)
    raw, = json.loads((directory / "python-raw.json").read_bytes())
    validate_sdk(case, result, [raw], directory)
    return result, raw


def validate_pair(case, native, sdk, evidence, sdk_raw):
    native_raw = evidence["diagnostic"]
    require(any(worker["entry"] == "openclaw/dist/infra/sqlite-store.worker.js" and worker["pid"] == native_raw["pid"]
                for worker in evidence["workers"]), "December light sweep lacks its SQLite worker")
    checksums = {("node_modules/openclaw", owner["relative"]): {"sha256": owner["artifactSha256"]}
                 for owner in OWNERS.values()}
    validate_dream_light_native(case, native, [native_raw], Path(native_raw["root"]).parent, checksums,
                                openclaw_version=VERSION)
    validate_sdk(case, sdk, [sdk_raw], Path(sdk_raw["workspace"]).parents[1], captured=True)
    require(_same_json(native, sdk), "December light sweep changed public files, events or phase state")
