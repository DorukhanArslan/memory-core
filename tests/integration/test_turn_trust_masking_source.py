"""Compare stored text, diagnostics, file bytes and trust with the tagged host."""
import json

from memory_remains import redact
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.tools.common import format_error_message
from memory_remains.turn_trust import TurnTrust
from tests.unit.test_host_kit_flush import TARGET, _kit, _session

PATTERNS = [r"CUST-[0-9]{14}"]
MARKER = "CUST-49387106253184"
CONTROL = "memory/control.md"


def test_pattern_masking_and_trusted_file_writes(tmp_path, run_openclaw_probe):
    text = f"Receipt {MARKER}. Public reference ABC-123."
    user = {"role": "user", "content": text, "timestamp": 1}
    assistant = {"role": "assistant", "content": [{"type": "text", "text": text}],
                 "api": "openai-responses", "provider": "openai", "model": "fixture",
                 "timestamp": 2, "stopReason": "stop"}
    steps = [
        {"file": TARGET, "text": "Published by the owner."},
        {"event": {"presentationOnly": True, "resultContentSource": "network"},
         "file": TARGET, "text": "Presentation only."},
        {"event": {"resultContentSource": "network"}, "file": CONTROL, "text": "Wrong file."},
        {"file": TARGET, "text": "Observed network content."},
        {"event": {"presentationOnly": False}, "file": TARGET, "text": "Later local result."},
    ]
    fixture = {"messages": [user, assistant], "error": "lookup failed: " + text,
               "patterns": PATTERNS, "target": TARGET, "control": CONTROL, "steps": steps}
    (tmp_path / "fixture.json").write_text(json.dumps(fixture))
    for root in [tmp_path / "sdk", tmp_path / "native"]:
        (root / "memory").mkdir(parents=True)
        (root / TARGET).write_text("Initial note.")
        (root / CONTROL).write_text("Control file.")

    config = redact.LoggingConfig(tuple(PATTERNS))
    previous = redact.get_logging_redaction_config()
    try:
        redact.configure_logging_redaction(config)
        database = tmp_path / "agent.sqlite"
        catalog = MemorySessionCatalog(database)
        catalog.upsert_session("agent:main:main", {"sessionId": "masking", "updatedAt": 1})
        for message in fixture["messages"]:
            catalog.append_message("masking", message, session_key="agent:main:main", logging_config=config)
        def contents(reader):
            return [event["message"]["content"] for event in reader.read_transcript("masking").events
                    if event.get("type") == "message"]
        masked = {"original": contents(catalog), "reopened": contents(MemorySessionCatalog(database)),
                  "error": format_error_message(ValueError(fixture["error"]))}
    finally:
        redact.configure_logging_redaction(previous)
    root = tmp_path / "sdk"
    ledger = MemoryArtifactProvenanceStore(root / "provenance.sqlite")
    turn = TurnTrust("turn", sender_is_owner=True)
    flush = _kit(root, artifact_provenance=ledger).request_flush(_session(), transcript=(), untrusted_turn=turn.is_tainted)
    results = []
    for step in steps:
        if "event" in step:
            turn.observe(step["event"])
        receipt = flush.dispatch("write", {"path": step["file"], "content": step["text"]})
        results.append({"ok": "error" not in receipt, "tainted": turn.is_tainted(),
                        "origin": ledger.read(workspace_dir=root, relative_path=TARGET).origin_class,
                        "target": (root / TARGET).read_text(), "control": (root / CONTROL).read_text()})
    assert [row["origin"] for row in results] == ["agent", "agent", "agent", "untrusted", "untrusted"]
    assert [row["ok"] for row in results] == [True, True, False, True, True]
    assert all(row["control"] == "Control file." for row in results)
    assert MARKER not in json.dumps(masked) and "ABC-123" in masked["error"]
    run_openclaw_probe(tmp_path, "src/agents", "openclaw_trust_masking.probe.ts", TRUST_CASE_DIR=str(tmp_path))
    assert results == json.loads((tmp_path / "trust-native.json").read_bytes())
    native = json.loads((tmp_path / "mask-native.json").read_bytes())
    assert masked["error"] == native["error"] == fixture["error"].replace(MARKER, "CUST-4…3184")
    source = [message["content"] for message in fixture["messages"]]
    protected = json.loads(json.dumps(source).replace(MARKER, "CUST-4…3184"))
    assert masked["original"] == masked["reopened"] == protected
    assert native["original"] == native["reopened"] == source
