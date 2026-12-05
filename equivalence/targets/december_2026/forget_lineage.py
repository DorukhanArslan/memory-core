"""Observe the December SDK on disposable literal forget fixtures and retain exact snapshots."""
from base64 import b64encode
import gzip
import hashlib
import json
from pathlib import Path

from equivalence import forget_boundaries, forget_lineage_outcomes
from equivalence.forget_lineage_sdk import run_forget_boundaries, run_forget_lineage


def observe_sdk(case, temporary):
    if case["operation"] == forget_boundaries.OPERATION:
        forget_boundaries.validate_case(case)
        run = run_forget_boundaries
    else:
        forget_lineage_outcomes.validate_case(case)
        run = run_forget_lineage
    directory = (temporary / case["id"]).resolve()
    result = run(case["input"], directory, openclaw_version="v2026.12.3")
    raw = json.loads((directory / "python-raw.json").read_bytes())
    snapshots = []
    for reference in raw["physical"]:
        path = Path(reference["path"])
        if path.is_symlink() or path.resolve().parent != directory:
            raise ValueError("SDK forget capture escaped its disposable fixture")
        payload = path.read_bytes()
        sha = hashlib.sha256(payload).hexdigest()
        if sha != reference["sha256"]:
            raise ValueError("SDK forget capture changed after publication")
        snapshots.append({"encoding": "gzip-json-base64", "uncompressedBytes": len(payload),
                          "sha256": sha, "data": b64encode(gzip.compress(payload, mtime=0)).decode()})
    return result, {"callsAndFiles": raw, "snapshots": snapshots}


def validate_workers(case, evidence, installed):
    """Bind each native worker to the case process, release seal and literal clock."""
    expected = {
        "openclaw/dist/infra/sqlite-store.worker.js",
        "openclaw/dist/config/sessions/session-transcript.worker.js",
        "openclaw/dist/extensions/memory-core/memory-search.worker.js",
    }
    workers = evidence["workers"]
    if not expected.issubset(w["entry"] for w in workers) or any(
            w["pid"] != evidence["diagnostic"]["pid"] or w["nowMs"] != case["input"]["nowMs"]
            or w["entry"] not in w["modules"] or not set(w["modules"]).issubset(installed)
            for w in workers):
        raise ValueError("December forget worker ownership, clock or package receipt changed")
