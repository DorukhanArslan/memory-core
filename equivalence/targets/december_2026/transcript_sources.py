"""December transcript transport, physical source receipts and real worker observations."""

import hashlib
import json
from pathlib import Path

from equivalence.get_contract import map_get_fixture_paths
from equivalence.harness import _same_json
from equivalence.transcript_boundaries import run_transcript_boundary
from equivalence.transcript_boundary_evidence import validate_transcript_boundary_raw

REQUIRED = {
    "dist/plugin-sdk/runtime-config-snapshot.js", "dist/plugin-sdk/memory-core-host-engine-sessions.js",
    "dist/session-entry-projection-Bw3AFwi4.mjs", "dist/session-files-B0nBqZZN.mjs",
    "dist/session-reset-recall-metadata-Dhgyf4jE.mjs",
}
SQLITE = {
    "dist/plugin-sdk/session-store-runtime.js", "dist/session-accessor-BizF2kjr.mjs",
    "dist/session-accessor.sqlite-transcript-store-C04Cah9r.mjs", "dist/session-accessor.sqlite-read-BNUY1WKS.mjs",
}
ARCHIVE = {"dist/archive-compression-CO7HBjGq.mjs", "dist/zstd-codec-DUOHW191.mjs"}
WORKER_PARENTS = {
    "dist/runtime-worker-url-bPHxsAON.mjs", "dist/worker-task-pool-eHzPixJe.mjs",
    "dist/session-transcript-read-worker-runtime-BEDc-b6X.mjs",
}
WORKER_READER = {
    "dist/config/sessions/session-transcript.worker.js",
    "dist/infra/shared-worker-host-session-transcript-projection-facts-scope-C100BJul.mjs",
    "dist/infra/shared-worker-host-session-entry-read-source-6cfsPxg2.mjs",
}


def worker_environment(case, home, package):
    traces = home / "traces"
    traces.mkdir()
    return {
        "NODE_OPTIONS": "--import=" + Path(__file__).with_name("transcript-worker.mjs").as_uri(),
        "DEC3_TRANSCRIPT_TRACES": str(traces),
        "DEC3_TRANSCRIPT_NOW_MS": str(case["input"]["nowMs"]),
        "DEC3_TRANSCRIPT_PACKAGES": str(package.parent),
    }


def collect_native(case, batch, home, package):
    """Bind each worker's files to the same archive seal as the main release."""
    row, = batch["rows"]
    if not row["ok"]:
        return
    raw = json.loads((home / "native-raw.json").read_bytes())
    pids, workers, imports = set(), [], []
    main_files = {p.removeprefix("openclaw/") for p in batch["installed"] if p.startswith("openclaw/")}
    for trace in sorted((home / "traces").glob("worker-*.jsonl")):
        content = trace.read_bytes()
        thread, *modules = [json.loads(line) for line in content.splitlines()]
        pid, tid = thread["pid"], thread["threadId"]
        entry = Path(thread["argv"][1]).relative_to(package.parent).as_posix()
        if (thread["kind"] != "worker" or thread["nowMs"] != case["input"]["nowMs"] or tid <= 0
                or trace.name != f"worker-{pid}-{tid}.jsonl" or entry not in {m["path"] for m in modules}):
            raise ValueError("Worker identity, entry or clock did not match the native source case")
        workers.append({**thread, "entry": entry, "modules": [m["path"] for m in modules],
                        "traceSha256": hashlib.sha256(content).hexdigest()})
        pids.add(pid)
        for module in modules:
            name, sha = module["path"], module["sha256"]
            if batch["installed"].setdefault(name, sha) != sha:
                raise ValueError("Loaded worker release file changed: " + name)
            if name.startswith("openclaw/"):
                imports.append({"package": "node_modules/openclaw", "path": name.removeprefix("openclaw/"),
                                "pid": pid, "threadId": tid})
    if len(pids) != 1:
        raise ValueError("Each transcript fixture requires its own native process and observed workers")
    validate_transcript_boundary_raw(row, case, raw, home, release_by_pid={pids.pop(): main_files},
                                     worker_imports=imports, openclaw_version="v2026.12.3")
    row["evidence"].update(diagnostic=raw, workers=workers)


def observe_sdk(case, temporary):
    directory = temporary / case["id"]
    result = run_transcript_boundary(case["input"], evidence_directory=directory, openclaw_version="v2026.12.3")
    raw, = json.loads((directory / "python-raw.json").read_bytes())
    public = map_get_fixture_paths({"provider": "none", "reads": [r["result"] for r in raw["reads"]]}, raw["fixtureBase"])
    if not _same_json(public, result) or len(raw["sourceCaptures"]) != len(result["reads"]):
        raise ValueError("SDK public transcript observations differ from their physical source receipts")
    return result, raw
