"""Bind the December promotion sidecar, write order and physical output to both actual callers."""

import hashlib
import json
from pathlib import Path

from equivalence.deep_consolidation_evidence import compare_deep_state
from equivalence.promotion_apply_family_evidence import validate_pair as validate_apply
from equivalence.promotion_apply_family_evidence import validate_receipts
from equivalence.promotion_apply_family_sdk import run_family_sdk
from equivalence.search_contract import _same_json
from equivalence.targets.december_2026.file_chunks import decode_chunks, file_bytes


def observe_sdk(case, temporary):
    directory = temporary / case["id"]
    result = run_family_sdk(case, directory, openclaw_version="v2026.12.3")
    (raw,) = json.loads((directory / "python-raw.json").read_bytes())
    return result, raw


def require(condition, message):
    if not condition:
        raise ValueError(message)


def publication_order(case, native):
    starts, ends = validate_receipts(native["ioReceipts"])
    successful = [row for seq, row in starts.items() if "error" not in ends[seq]]
    def calls(name):
        return [x for x in successful if x["operation"] == name]

    workspace = Path(native["workspace"])
    digest = hashlib.sha256(str(workspace).encode()).hexdigest()
    sidecar = Path(native["environment"]["OPENCLAW_STATE_DIR"]) / "locks" / f"memory-promotion-{digest}.lock"
    renames = [r for r in calls("native.renameNoReplace") if r["arguments"][-1] == sidecar.name]
    writes = [r for r in calls("fs.rename") if Path(r["arguments"][1]).name in {"MEMORY.md", "DREAMS.md"}]
    reads = calls("store[short-term-recall].entriesInKeyRange")
    if case["id"] == "promotion-apply-daily-file-quarantine":
        require(reads and not renames and not writes, "The wholly quarantined case must read and never publish")
        return
    (rename,) = renames
    target_dir, temp, dest_dir, _ = rename["arguments"]
    require(target_dir == dest_dir and {d["path"] for d in rename["descriptors"]} == {str(sidecar.parent)},
            "Sidecar publication used a foreign directory")
    (opened,) = [x for x in calls("native.openBeneath") if x["arguments"][1] == temp]
    opened_result = ends[opened["sequence"]]["result"]
    fd = opened_result["fd"]
    require(type(fd) is int and opened_result["containment"] == "kernel-atomic"
            and {d["path"] for d in opened["descriptors"]} == {str(sidecar.parent)},
            "The native temporary sidecar was not safely opened in its real directory")
    writes_to_lock = [r for r in calls("fs.writeSync") if r["arguments"][0] == fd]
    syncs = [r for r in calls("fs.fsyncSync") if r["arguments"][0] == fd]
    require(writes_to_lock and syncs and ends[opened["sequence"]]["sequence"] < writes_to_lock[0]["sequence"]
            < syncs[-1]["sequence"] < rename["sequence"], "The staged lock was not written and synced before publication")
    (close,) = [x for x in calls("native.closeOwnedFd") if x["arguments"] == [fd]
                and x["descriptors"] == [{"fd": fd, "path": str(sidecar)}]]
    locked, released = ends[rename["sequence"]]["sequence"], close["sequence"]
    require(any(ends[r["sequence"]]["sequence"] < opened["sequence"] for r in reads)
            and any(locked < r["sequence"] < released for r in reads),
            "The committed sidecar did not protect a fresh authoritative store read")
    if case["input"].get("completion"):
        (completion,) = calls("host.complete")
        require(ends[completion["sequence"]]["sequence"] < opened["sequence"],
                "External plan or interleaved mutation ran inside the publication lock")
    for write in writes:
        source, target = map(Path, write["arguments"])
        require(source.parent == target.parent == workspace, "Promotion publication escaped its workspace")
        if case["id"] == "deep-consolidation-concurrent-edit" and target.name == "DREAMS.md":
            require(ends[released]["sequence"] < write["sequence"], "Skip history preceded release of the promotion lock")
        else:
            require(locked < write["sequence"] < ends[write["sequence"]]["sequence"] < released,
                    "Promotion files were not atomically published inside the correct lock")
    memory = [r for r in writes if Path(r["arguments"][1]).name == "MEMORY.md"]
    dreams = [r for r in writes if Path(r["arguments"][1]).name == "DREAMS.md"]
    marks = [r for r in calls("store[short-term-recall].register") if locked < r["sequence"] < released]
    backups = [r for r in calls("store[dreaming-memory-backups].register") if locked < r["sequence"] < released]
    if memory:
        if native["output"]["before"]["recall"]["entries"]:
            require(marks and ends[memory[-1]["sequence"]]["sequence"] < marks[0]["sequence"],
                    "The persisted recall marker preceded MEMORY.md")
        else:
            require(not marks and not native["output"]["after"]["recall"]["entries"], "A direct candidate gained a stored row")
    if dreams:
        require(marks and ends[marks[-1]["sequence"]]["sequence"] < dreams[0]["sequence"],
                "DREAMS.md was published before durable recall marking")
    if case["id"] in {
        "promotion-apply-add-only-preimage-origin-and-dreams-publication",
        "deep-consolidation-added", "deep-consolidation-merged", "deep-consolidation-superseded",
    }:
        require(backups and memory and ends[backups[-1]["sequence"]]["sequence"] < memory[0]["sequence"],
                "Promotion lost its original preimage or published the preimage after MEMORY.md")


def validate_pair(case, native, sdk, evidence, sdk_raw):
    require(evidence["nativeAddon"] == {
        "name": "@openclaw/fs-safe-linux-x64-gnu/fs-safe-native.node",
        "sha256": "1b90dea7f5ca90a442d76d0a20c1363fed7c09aa9d772e4e88ff6c716e039b4c",
    }, "The runtime did not map the pinned December native FS binding")
    chunks = decode_chunks(evidence["fileChunks"])
    raw = evidence["diagnostic"]
    snapshots = []
    for snapshot in raw["snapshots"]:
        tree = [{**entry, "bytes": file_bytes(entry["bytes"], chunks).hex()} if entry["kind"] == "file" else entry
                for entry in snapshot["fsTree"]]
        snapshots.append({**snapshot, "fsTree": tree})
    complete = {**raw, "snapshots": snapshots}
    validate_apply(case, complete, sdk_raw, native, sdk, check_native=publication_order)
    if case["operation"] == "deep-consolidation-runtime":
        native_state, sdk_state = compare_deep_state(case, complete, sdk_raw)
        require(_same_json(native_state, sdk_state), "The reopened SDK and native preimages or origins differ")
