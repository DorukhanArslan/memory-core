"""Reopen each December index and check the real session write and complete SQL projection."""

from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from equivalence.entry_provenance_evidence import (
    ENTRY_PROFILES, _require as require, _same as same, validate_entry_observations,
)
from equivalence.entry_provenance_runtime import _physical
from equivalence.get_contract import map_get_fixture_paths
from equivalence.recovery_index_evidence import ReadImage
from equivalence.targets.december_2026.entry_provider import _physical_state
from equivalence.targets.december_2026.file_chunks import decode_chunks, file_bytes


def validate(case, public, evidence, sdk_raw):
    value = case["input"]
    kind = ENTRY_PROFILES[case["operation"]]
    raw = evidence["diagnostic"]
    same(raw["kind"], kind, "Wrong native entry profile")
    same(raw["input"], value, "Changed native entry input")
    same(sdk_raw["kind"], kind, "Wrong SDK entry profile")
    same(sdk_raw["input"], value, "Changed SDK entry input")
    same(evidence["plugins"], [{"id": "memory-core", "status": "loaded"}], "Missing registered memory plugin")
    require(sdk_raw["config"]["openclaw_version"] == "v2026.12.3", "SDK target changed")
    workers = [w for w in evidence["workers"] if w["pid"] == raw["pid"]]
    required = {"openclaw/dist/extensions/memory-core/memory-index.worker.js", "openclaw/dist/infra/sqlite-store.worker.js"}
    if kind == "session-projection":
        required.add("openclaw/dist/config/sessions/session-transcript.worker.js")
    require(required <= {w["entry"] for w in workers}, "Missing the genuine index or transcript worker")
    require(any(w["entry"] == "openclaw/dist/infra/sqlite-store.worker.js" and
                "openclaw/dist/manager-publication.worker-C_02LFum.mjs" in w["modules"] for w in workers),
            "SQLite worker did not load the released publication owner")
    images = evidence["images"]
    pieces = decode_chunks(evidence["fileChunks"])
    require(set(pieces) == {piece for image in images for piece in image["image"]["chunks"]},
            "Unbound SQLite snapshot bytes")
    snapshots = []
    sdk_steps = []
    events = value.get("sessions", [{}])[0].get("events")
    with TemporaryDirectory(prefix="december-entry-images-") as folder:
        for step, image, cut, sdk_cut in zip(value["steps"], images, raw["snapshots"], sdk_raw["snapshots"], strict=True):
            label = step["label"]
            same([image["label"], cut["label"], sdk_cut["label"]], [label] * 3, "Missing or reordered index cut")
            same(image["transaction"], {"mode": "deferred", "active": True}, "Native index read lacked a transaction")
            filename = Path(folder) / "cut.sqlite"
            filename.write_bytes(file_bytes(image["image"], pieces))
            database = ReadImage(filename)
            with closing(database.connect()) as db:
                same(db.execute("PRAGMA quick_check").fetchall(), [("ok",)], "Invalid SQLite backup")
            snapshots.append({**cut, "physical": _physical(database)})
            tables = {t["name"]: t["rows"] for t in sdk_cut["physical"]["tables"]}
            same(_physical_state(tables.__getitem__, native=False), sdk_cut["state"],
                 "SDK public index differs from its complete physical rows")
            if kind == "session-projection":
                events = step.get("events", events)
                records = next(t["rows"] for t in sdk_cut["sessionPhysical"]["tables"] if t["name"] == "memory_session_events")
                records = sorted((r for r in records if r["agent"] == "main" and r["session_id"] == value["sessionId"]),
                                 key=lambda r: r["seq"])
                same([r["seq"] for r in records], list(range(1, len(events) + 1)), "SDK durable transcript sequence changed")
                same([json.loads(r["event_json"]) for r in records], events, "SDK durable transcript events changed")
            sdk_steps.append({key: sdk_cut[key] for key in ("label", "state", "sources")})
    validate_entry_observations({**raw, "snapshots": snapshots}, value, public, openclaw_version="v2026.12.3")
    same(map_get_fixture_paths({"provider": "none", "steps": sdk_steps}, sdk_raw["fixtureBase"]), public,
         "SDK transcript, provenance or published state differs from the release")
