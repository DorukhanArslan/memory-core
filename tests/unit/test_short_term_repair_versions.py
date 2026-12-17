import json
from datetime import UTC, datetime

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation import (
    audit_short_term_promotion_artifacts,
    repair_short_term_promotion_artifacts,
)
from memory_remains.consolidation.store import phase_signal_store_path, recall_store_path
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY as IDENTITY


NOW = int(datetime(2026, 5, 8, 12, tzinfo=UTC).timestamp() * 1000)
NOW_ISO = "2026-05-08T12:00:00.000Z"
OLD = "2026-05-07T10:00:00.000Z"
LIVE = "memory/2026-05-07.md"


@pytest.fixture
def config(tmp_path):
    config = MemoryConfig(tmp_path)
    note = tmp_path / LIVE
    note.parent.mkdir()
    note.write_text("Storage rotation policy.\n", encoding="utf-8")
    return config


def recall_entry(path, days, last_recalled=OLD):
    return {
        "path": path, "source": "memory", "startLine": 1, "endLine": 1,
        "snippet": "Storage rotation policy.", "lastRecalledAt": last_recalled,
        "recallDays": days,
    }


def write_store(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "updatedAt": OLD, "entries": entries}), encoding="utf-8")


@pytest.mark.parametrize(("initial", "last_recalled", "september_days", "december_days"), [
    (["2026-05-02"], OLD, ["2026-05-02", "2026-05-07"], ["2026-05-02"]),
    ([], OLD, ["2026-05-07"], ["2026-05-07"]),
    ([], "unknown", ["2026-05-08"], ["2026-05-08"]),
])
def test_repair_recall_days(config, initial, last_recalled, september_days, december_days):
    path = recall_store_path(config.workspace_dir)
    write_store(path, {"live": recall_entry(LIVE, initial, last_recalled)})
    before = path.read_bytes()
    expected = december_days

    repaired = repair_short_term_promotion_artifacts(config, NOW, identity=IDENTITY)

    assert repaired.changed is repaired.rewrote_store is (expected != initial)
    assert json.loads(path.read_bytes())["entries"]["live"]["recallDays"] == expected
    if expected == initial:
        assert path.read_bytes() == before
    audit = audit_short_term_promotion_artifacts(config, NOW, identity=IDENTITY)
    assert audit.spaced_entry_count == int(len(expected) > 1)


def test_dangling_repair_preserves_unrelated_december_phase_signals(config):
    recall = recall_store_path(config.workspace_dir)
    write_store(recall, {
        "live": recall_entry(LIVE, ["2026-05-07"]),
        "gone": recall_entry("memory/missing.md", ["2026-05-07"]),
    })
    phase = phase_signal_store_path(config.workspace_dir)
    live_signal = {"lightHits": "3", "sourceAnnotation": {"label": "retained"}}
    write_store(phase, {"gone": {"lightHits": 2}, "live": live_signal})

    before = audit_short_term_promotion_artifacts(config, NOW, identity=IDENTITY)
    assert before.entry_count == 2 and before.dangling_entry_count == 1
    repaired = repair_short_term_promotion_artifacts(config, NOW, identity=IDENTITY)

    assert repaired.removed_dangling_entries == 1 and repaired.rewrote_store
    assert set(json.loads(recall.read_bytes())["entries"]) == {"live"}
    after = audit_short_term_promotion_artifacts(config, NOW, identity=IDENTITY)
    assert after.entry_count == 1 and after.dangling_entry_count == 0
    signals = json.loads(phase.read_bytes())
    if True:
        assert signals["entries"] == {"live": live_signal}
        assert signals["updatedAt"] == OLD
    else:
        assert signals["entries"] == {"live": {"key": "live", "lightHits": 3, "remHits": 0}}
        assert signals["updatedAt"] == NOW_ISO
