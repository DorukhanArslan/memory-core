"""Bind both original workspace owners and their real SQLite workers to the release."""
from pathlib import Path
import json

from equivalence.targets.december_2026.transcript_sources import collect_workers, worker_environment
from equivalence.workspace_isolation_evidence import validate_workspace_isolation_raw

WORKER_MODULES = {
    "openclaw/dist/extensions/memory-core/memory-index.worker.js",
    "openclaw/dist/manager-index.worker-BfVMy1iN.mjs",
}
HOST_MODULES = {
    "openclaw/dist/plugin-sdk/memory-core-host-engine-foundation.js",
    "openclaw/dist/plugin-sdk/memory-core-host-engine-storage.js",
    "openclaw/dist/plugin-sdk/memory-host-search.js",
    "openclaw/dist/loader-runtime-load-58WR6Xz8.mjs",
    "openclaw/dist/extensions/memory-core/index.js",
    "openclaw/dist/extensions/memory-core/manager-runtime.js",
    "openclaw/dist/dreaming-dreams-file-BDSlVgsf.mjs",
    "openclaw/dist/session-ingestion-CS2EPk_t.mjs",
    "openclaw/dist/short-term-promotion-BjPaWHiV.mjs",
}


def collect_native(case, batch, home: Path, package: Path):
    row, = batch["rows"]
    if not row["ok"]:
        return
    raw = json.loads((home / "native-raw.json").read_bytes())
    snapshot, = raw
    if row["id"] != case["id"] or not HOST_MODULES <= batch["installed"].keys():
        raise ValueError("Missing isolated workspace release owner or case identity")
    pids, workers, _ = collect_workers(batch, home, package, expected_now=case["input"]["nowMs"])
    if pids != {snapshot["pid"]} or not any(WORKER_MODULES <= set(w["modules"]) for w in workers):
        raise ValueError("Missing same-process workspace index worker wrapper and implementation")
    validate_workspace_isolation_raw(case, row["result"], raw, home)
    row["evidence"].update(diagnostic=raw, workers=workers)
