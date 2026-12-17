"""A failed update must leave the previous recall evidence available for recovery."""

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation.recall import record_short_term_phase_signals, record_short_term_recalls
from memory_remains.consolidation.store import phase_signal_store_path, recall_store_path

NOW = 1_800_000_000_000


@pytest.mark.parametrize("kind", ["recall", "phase"])
@pytest.mark.parametrize("damage", ["truncated", "invalid-entries"])
def test_update_preserves_unreadable_store_and_recovers_after_restore(tmp_path, kind, damage):
    config = MemoryConfig(tmp_path)

    def record(word, now):
        if kind == "phase":
            return record_short_term_phase_signals(config=config, keys=[word], phase="light", now_ms=now)
        line = 1 if word == "cobalt" else 2
        return record_short_term_recalls(
            config=config, query=word, now_ms=now,
            results=[{"path": "memory/2026-12-12.md", "source": "memory", "snippet": word,
                      "startLine": line, "endLine": line, "score": 0.9}],
        )

    path = (recall_store_path if kind == "recall" else phase_signal_store_path)(tmp_path)
    record("cobalt", NOW)
    original = path.read_bytes()
    damaged = original.rstrip()[:-1] if damage == "truncated" else b'{"entries":["cobalt"]}'
    path.write_bytes(damaged)
    with pytest.raises(ValueError):
        record("amber", NOW + 1)
    assert path.read_bytes() == damaged
    path.write_bytes(original)
    record("amber", NOW + 1)
    assert all(marker in path.read_bytes() for marker in (b"amber", b"cobalt"))
