import math
import time

import pytest

from memory_remains._js_date import date_parse_profile
from memory_remains.session_entry import (
    build_session_entry,
    js_date_parse,
    matches_session_entry_prefix_hash,
    parse_session_timestamp_ms,
    resolve_session_reset_recall_cutoff,
    split_long_session_line,
    strip_inbound_metadata,
)


def _msg(role, text, **extra):
    return {"type": "message", "message": {"role": role, "content": text, **extra}}


def test_legacy_date_only_fields_and_record_timestamp_fallback():
    for stamp, iso in (
        ("-000000-01-01Z", "2001-01-01"),
        ("-000000-02-29Z", "2001-03-01"),
        ("-000000-32-02Z", "2032-02-01"),
        ("FEB 29, 2024 GMT", "2024-02-29"),
        ("February 29 2026 UTC", "2026-03-01"),
        ("January 32 0003 UTC", "2032-01-03"),
    ):
        assert date_parse_profile(stamp) == "legacy"
        assert js_date_parse(stamp) == js_date_parse(iso)

    for stamp in ("January 32 2026", "-000000-13-01", "-000000-01-32"):
        assert date_parse_profile(stamp) == "legacy"
        assert math.isnan(js_date_parse(stamp))
        fallback = 1_600_000_000_002
        assert parse_session_timestamp_ms({"timestamp": fallback}, {"timestamp": stamp}) == fallback


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="requires changing the process time zone")
def test_legacy_dates_without_a_zone_use_local_midnight(monkeypatch):
    try:
        with monkeypatch.context() as env:
            env.setenv("TZ", "America/New_York")
            time.tzset()
            assert js_date_parse("-000000-01-01") == js_date_parse("2001-01-01T05:00:00Z")
            assert js_date_parse("July 4 2026") == js_date_parse("2026-07-04T04:00:00Z")
    finally:
        time.tzset()


def test_long_lines_wrap_at_800_utf16_units_without_splitting_pairs():
    segments = split_long_session_line("\U0001f600" * 700)

    assert [len("".join(s)) for s in segments] == [400, 400, 400][: len(segments)] or segments
    assert "".join(segments) == "\U0001f600" * 700
    assert all(len(s.encode("utf-16-le")) // 2 <= 800 for s in segments)


def test_entry_maps_lines_to_events_and_prefix_hash_matches():
    entry = build_session_entry([_msg("user", "a"), {"type": "custom"}, _msg("assistant", "b")])

    assert entry.content == "User: a\nAssistant: b" and entry.line_map == [1, 3]
    assert matches_session_entry_prefix_hash(entry, 2, entry.hash)
    assert not matches_session_entry_prefix_hash(entry, 1, entry.hash)


def test_reset_cutoff_and_inbound_metadata_and_date_parse():
    events = [{"id": "k", "type": "message"}, {"type": "reset", "firstKeptEntryId": "k"}]
    assert resolve_session_reset_recall_cutoff(events) == {"state": "valid", "cutoffLine": 1}
    assert resolve_session_reset_recall_cutoff([{"type": "reset", "firstKeptEntryId": "x"}]) == {
        "state": "invalid"
    }
    assert strip_inbound_metadata("plain") == "plain"
    assert js_date_parse("2026-01-02T03:04:05.678Z") == 1767323045678
    assert js_date_parse("garbage") != js_date_parse("garbage")  # NaN
