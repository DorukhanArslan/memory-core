"""An unavailable daily file consumes three attempts per compaction cycle."""

import json
from dataclasses import replace

from memory_remains.host import SessionState
from memory_remains.session_catalog import MemorySessionCatalog
from tests.unit.test_host_kit_flush import DUE, TARGET, TRANSCRIPT, _kit


def test_flush_failure_budget_and_next_cycle_match_after_reopen(tmp_path, run_openclaw_probe):
    key = "agent:main:main"
    cycles = (2, 2, 2, 2, 3)
    sdk_root, native_root = tmp_path / "sdk", tmp_path / "native"
    for root in (sdk_root, native_root):
        target = root / "workspace" / TARGET
        target.mkdir(parents=True)
        (target / "keep").write_bytes(b"operator data\n")

    kit = _kit(sdk_root / "workspace")
    path = sdk_root / "sessions.sqlite"
    session = SessionState.new(session_key=key, session_id="file-failure")
    MemorySessionCatalog(path).upsert_session(key, dict(session.entry))
    sdk = []
    for cycle in cycles:
        catalog = MemorySessionCatalog(path)
        session = replace(session, entry={**catalog.get_session_entry(key), "compactionCount": cycle})
        record = kit.after_turn(session, usage=DUE, transcript=TRANSCRIPT)
        assert record.flush is None
        failure = record.flush_failure
        outcome = ("exhausted" if failure.exhausted else "failed") if failure else "skipped"
        catalog.upsert_session(key, dict(record.session.entry))
        saved = MemorySessionCatalog(path).get_session_entry(key)
        sdk.append({"cycle": saved["compactionCount"], "state": saved["memoryFlush"], "outcome": outcome})
    (native_root / "failure.json").write_text(json.dumps({"key": key, "day": TARGET, "cycles": cycles}))
    run_openclaw_probe(native_root, "src/auto-reply/reply", "openclaw_flush_failure.probe.ts",
                      FLUSH_CASE_DIR=str(native_root), OPENCLAW_STATE_DIR=str(native_root / "state"))
    assert [row["outcome"] for row in sdk] == ["failed", "failed", "exhausted", "skipped", "failed"]
    assert sdk == json.loads((native_root / "failures.json").read_bytes())
    for root in (sdk_root, native_root):
        assert (root / "workspace" / TARGET / "keep").read_bytes() == b"operator data\n"
