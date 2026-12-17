"""Compare completed archive reads and partial final frames on the pinned runtime."""

import json
import sys

import pytest

from memory_remains.session_archive_codec import read_session_transcript_bytes


def compress(data):
    if sys.version_info >= (3, 14):
        from compression import zstd

        return zstd.compress(data)
    import zstandard

    return zstandard.ZstdCompressor().compress(data)


def test_archive_frames_match_on_repeated_read(tmp_path, run_openclaw_probe):
    first = '{"type":"session","id":"cedar"}\r\n'.encode()
    second = '{"type":"message","message":{"role":"user","content":"Cedar 🌿"}}\n'.encode()
    body = first + second
    # Keep exact JSONL bytes, including CRLF, the final newline and multibyte text.
    inputs = {
        "plain.jsonl": body,
        "single.zst": compress(body),
        "empty-records.zst": compress(b""),
        "joined.zst": compress(first) + compress(second),
        "interrupted.zst": compress(first) + compress(second)[:-1],
    }
    directory = tmp_path / "archives"
    directory.mkdir()
    for name, data in inputs.items():
        (directory / name).write_bytes(data)

    expected = {name: body.hex() for name in ("plain.jsonl", "single.zst", "joined.zst")}
    expected.update({"empty-records.zst": "", "interrupted.zst": None})
    for name, value in expected.items():
        source = directory / name
        for _ in range(2):
            if value is None:
                with pytest.raises(ValueError, match="Incomplete"):
                    read_session_transcript_bytes(source)
            else:
                assert read_session_transcript_bytes(source).hex() == value
    run_openclaw_probe(
        tmp_path,
        "src/config/sessions",
        "openclaw_archive_read.probe.ts",
        ARCHIVE_CASE_DIR=str(tmp_path),
    )
    native = json.loads((tmp_path / "observed.json").read_bytes())
    assert native == expected
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == inputs
