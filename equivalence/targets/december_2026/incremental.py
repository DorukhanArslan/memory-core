"""Check December's persisted refreshes and the published heading/body regression."""
from dataclasses import replace
import json
import os
from pathlib import Path

from equivalence.harness import _same_json
from equivalence.index_lifecycle import _normalize, run_index_lifecycle

FAMILY = "indexing.incremental-sync"
CONTROL_ID = "december-indexed-heading-with-long-paragraph"
HEADING_FAMILIES = (FAMILY, "chunking.markdown-boundaries", "chunking.utf16-cjk-budget")


def heading_control():
    text = "# Plan\n" + ("The irrigation starts at dawn. " * 60)[:1598]
    return {
        "id": CONTROL_ID, "operation": "published-headings-runtime", "requirement": FAMILY, "covers": [],
        "driverScope": "Index a two-line note with the ordinary 400-token setting; close and reopen the manager.",
        "normalizationPolicy": "Compare every published chunk field and retained writer clocks; keep full raw snapshots.",
        "input": {"mtimeMs": 1700000000000, "files": {"memory/notes.md": text},
                  "steps": [{"label": "initial"}, {"label": "reopened-unchanged", "reopen": True}]},
    }


def observe_heading_upgrade(output, case):
    """Reopen the SDK's supported v5 layout and rebuild it without touching the note."""
    from memory_core.config import MemoryConfig
    from memory_core.flags import FeatureFlags
    from memory_core.index.sqlite_store import SQLiteMemoryStore
    from memory_core.workspace import MemoryWorkspace

    workspace = output / "workspace"
    note = workspace / "memory/notes.md"
    note.parent.mkdir(parents=True)
    note.write_text(case["input"]["files"]["memory/notes.md"], encoding="utf-8")
    os.utime(note, ns=(case["input"]["mtimeMs"] * 1_000_000,) * 2)
    host = MemoryWorkspace(workspace)
    config = MemoryConfig(workspace_dir=workspace, store_path=output / "upgrade.sqlite",
                          flags=FeatureFlags(vector_search=False))

    def read(store):
        raw = store.read_published_index()
        meta = next(json.loads(r["value"]) for r in raw["meta"] if r["key"] == "memory_index_meta_v1")
        return {"identity": store.index_identity(), "meta": meta, "chunks": raw["chunks"]}

    old = SQLiteMemoryStore(config, None)
    old.reindex(host)
    legacy = read(old)
    config = replace(config, openclaw_version="v2026.12.3")
    current = SQLiteMemoryStore(config, None)
    before = read(current)
    current.reindex(host)
    after = read(current)
    return {"legacy": legacy, "before": before, "after": after, "reopened": read(SQLiteMemoryStore(config, None))}


def observe_sdk(case, temporary: Path):
    output = temporary / "sdk-lifecycle" / case["id"]
    result = run_index_lifecycle(case["input"], evidence_directory=output, openclaw_version="v2026.12.3")
    raw = json.loads((output / "python-raw.json").read_bytes())
    if case["operation"] == "published-headings-runtime":
        result["snapshots"] = [{"label": step["label"], "error": step["error"], "chunks": step["state"]["chunks"]}
                               for step in result["snapshots"]]
        return result, {"phases": raw, "upgrade": observe_heading_upgrade(output, case)}
    return result, raw


def validate_pair(case, native, sdk, evidence, sdk_raw, packet):
    control = case["operation"] == "published-headings-runtime"
    if control and not _same_json(case, heading_control()):
        raise ValueError("Unexpected public heading control definition")
    if "openclaw/dist/extensions/memory-core/manager-runtime.js" not in packet["installed"]:
        raise ValueError("Missing released memory index manager")
    if control:
        upgrade = sdk_raw["upgrade"]
        old, before, after = (upgrade[key] for key in ("legacy", "before", "after"))
        if not (
            old["meta"]["chunkingVersion"] == 5 and len(old["chunks"]) == 2
            and old["identity"]["status"] == "valid" and before["identity"]["status"] == "mismatched"
            and _same_json(old["chunks"], before["chunks"]) and _same_json(old["meta"], before["meta"])
            and after["identity"]["status"] == "valid" and after["meta"]["chunkingVersion"] == 7
            and after["meta"]["embeddingInputFormatVersion"] == 0 and len(after["chunks"]) == 1
            and after["chunks"][0]["text"] == case["input"]["files"]["memory/notes.md"]
            and _same_json(upgrade["reopened"], after)
        ):
            raise ValueError("SDK v5 heading index was not rebuilt into a durable v7 index")
        sdk_raw = sdk_raw["phases"]
    steps = case["input"]["steps"]
    for result, raw in ((native, evidence["diagnostic"]), (sdk, sdk_raw)):
        if result["provider"] != "none" or len(steps) != len(result["snapshots"]) or len(raw) != len(steps):
            raise ValueError("Incomplete managed index history")
        previous = None
        for step, receipt, snapshot in zip(steps, raw, result["snapshots"], strict=True):
            if step["label"] != receipt["label"] or receipt["label"] != snapshot["label"]:
                raise ValueError("Managed index steps differ")
            state = _normalize(receipt["raw"], previous)
            previous = receipt["raw"]
            key = "chunks" if control else "state"
            if not _same_json(snapshot[key], state["chunks"] if control else state):
                raise ValueError("Published index snapshot differs from its persisted rows")
            expected_error = {"kind": "injected-chunk-write-failure"} if step.get("failChunkWrite") else None
            if not _same_json(expected_error, snapshot["error"]):
                raise ValueError("Managed index error differs from the requested operation")
            if control and _same_json(native, sdk):
                text = case["input"]["files"]["memory/notes.md"]
                chunks = [(c["path"], c["startLine"], c["endLine"], c["text"], c["identityRetained"])
                          for c in snapshot["chunks"]]
                if chunks != [("memory/notes.md", 1, 2, text, bool(step.get("reopen")))]:
                    raise ValueError("The published heading and its body did not survive as one chunk")
