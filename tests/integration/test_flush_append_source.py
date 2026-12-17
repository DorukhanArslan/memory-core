"""Compare the daily writer and its persisted trust records on the same input."""

import json

from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from tests.unit.test_host_kit_flush import NOW_MS, TARGET, _kit, _session


def test_append_and_trust_match_tagged_daily_writer(tmp_path, run_openclaw_probe, monkeypatch):
    other = "memory/other-day.md"
    old = "- Remember the weekly review."
    new = "\n\n- The next review is Monday.\r\n"
    writes = [
        {"file": TARGET, "content": old + "\n\n" + new, "tainted": True},
        {"file": other, "content": new, "tainted": True},
        {"file": TARGET, "content": new, "tainted": False},
        {"file": TARGET, "content": new, "tainted": True},
        {"file": TARGET, "content": "- Unverified note.\n", "tainted": True},
    ]
    sdk_root = tmp_path / "sdk"
    native_root = tmp_path / "native"
    for workspace in (sdk_root, native_root / "workspace"):
        (workspace / "memory").mkdir(parents=True)
        (workspace / TARGET).write_bytes(old.encode())
        (workspace / other).write_bytes(b"Operator control file.\n")
    store = MemoryArtifactProvenanceStore(sdk_root / "provenance.sqlite")
    monkeypatch.setattr("memory_remains.memory_write_provenance.time.time_ns", lambda: NOW_MS * 1_000_000)
    tainted = False
    flush = _kit(sdk_root, artifact_provenance=store).request_flush(
        _session(), transcript=(), untrusted_turn=lambda: tainted)
    assert flush is not None
    sdk = []
    for request in writes:
        tainted = request["tainted"]
        result = flush.dispatch("write", {"path": request["file"], "content": request["content"]})
        receipt = {"error": result["error"]} if "error" in result else result["details"]
        records = [{"relativePath": name, "provenance": {
            "fileHash": row.file_hash, "originClass": row.origin_class, "observedAt": row.observed_at,
            "sessionId": row.session_id, "sessionKey": row.session_key,
        }} for name, row in store.list(sdk_root)]
        sdk.append({"receipt": receipt, "notes": [(sdk_root / file).read_bytes().hex() for file in (TARGET, other)],
                    "records": records})
    fixture = {"writes": writes, "day": TARGET, "other": other, "time": NOW_MS,
               "id": flush.execution_session_id, "key": flush.execution_session_key}
    (native_root / "append.json").write_text(json.dumps(fixture))
    run_openclaw_probe(native_root, "src/agents", "openclaw_flush_append.probe.ts",
                      FLUSH_CASE_DIR=str(native_root), OPENCLAW_STATE_DIR=str(native_root / "state"))
    native = json.loads((native_root / "result.json").read_bytes())
    assert [r["receipt"].get("changed", False) for r in sdk] == [False, False, True, False, True]
    assert [r["records"][0]["provenance"]["originClass"] if r["records"] else None for r in sdk] == [
        None, None, "agent", "agent", "untrusted"]
    assert sdk == native
