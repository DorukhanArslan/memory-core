"""Read transcript archives without changing the decoded JSONL bytes."""
from __future__ import annotations

from pathlib import Path
import sys


def read_session_transcript_bytes(path: Path) -> bytes:
    """Read plain JSONL or a Zstandard archive using native frame semantics.

    A registered archive keeps its source identity and filesystem metadata;
    decoding does not publish a second materialized transcript or index it.
    """
    return decode_session_transcript_bytes(
        path.read_bytes(), compressed=path.name.endswith(".zst"))


def decode_session_transcript_bytes(
    data: bytes, *, compressed: bool) -> bytes:
    """Decode an already admitted file without reopening its path."""
    if not compressed:
        return data
    if sys.version_info >= (3, 14):
        from compression import zstd

        new_decoder = zstd.ZstdDecompressor
    else:
        import zstandard

        new_decoder = zstandard.ZstdDecompressor().decompressobj
    decoder = new_decoder()

    # Publish text only after the last compressed frame ends cleanly.
    decoded = bytearray()
    for offset in range(0, len(data), 65536):
        chunk = data[offset:offset + 65536]
        while chunk:
            if decoder.eof:
                decoder = new_decoder()
            decoded.extend(decoder.decompress(chunk))
            chunk = decoder.unused_data
    if not decoder.eof:
        raise ValueError("Incomplete Zstandard transcript archive")
    return bytes(decoded)
