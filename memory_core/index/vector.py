from __future__ import annotations

from array import array
from collections.abc import Callable, Sequence
from ctypes import c_float
import json
import math
import struct


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Native cosine over the shared prefix; absent dimensions do not enter either norm."""
    if not a or not b:
        return 0.0

    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for av, bv in zip(a, b):
        # SQLite's native vector codec and JavaScript arithmetic use binary64.
        # A null coordinate follows the native helper's nullish-zero fallback.
        av = 0.0 if av is None else float(av)
        bv = 0.0 if bv is None else float(bv)
        dot += av * bv
        norm_a += av * av
        norm_b += bv * bv

    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


def sqlite_vec_scorer(query: Sequence[float]) -> Callable[[Sequence[float]], float]:
    """Score an indexed vector with sqlite-vec 0.1.9 cosine-distance precision.

    The extension stores coordinates, dot products, sums of squares and the
    final distance as float32. OpenClaw subtracts that distance from 1 in
    binary64. Prepare the query once for the entire scan.
    """
    coordinates = array("f", (float(value) if value is not None else 0.0 for value in query))
    squared = 0.0
    for value in coordinates:
        squared = c_float(squared + c_float(value * value).value).value
    query_norm = math.sqrt(squared)

    def score(document: Sequence[float]) -> float:
        if len(document) != len(coordinates):
            return cosine_similarity(query, document)
        dot = norm = 0.0
        for a, b in zip(coordinates, array("f", document)):
            dot = c_float(dot + c_float(a * b).value).value
            norm = c_float(norm + c_float(b * b).value).value
        if not norm or not query_norm:
            return 0.0
        distance = c_float(1.0 - dot / (query_norm * math.sqrt(norm))).value
        return 1.0 - distance

    return score


def decode_memory_embedding(raw: str | bytes | bytearray | memoryview) -> list[float]:
    """Read a derived vector without letting corrupt rows interrupt candidate search.

    Ordinary Python rows retain their private JSON encoding. Binary rows use the
    native persistent little-endian binary64 codec, including its invalid-length
    and non-finite rejection. Both representations produce the same logical array.
    """
    if isinstance(raw, (bytes, bytearray, memoryview)):
        encoded = bytes(raw)
        if len(encoded) % 8:
            return []
        values = [coordinate[0] for coordinate in struct.iter_unpack("<d", encoded)]
    elif isinstance(raw, str):
        try:
            values = json.loads(raw)
        except (ValueError, TypeError):
            return []
        if not isinstance(values, list):
            return []
    else:
        return []
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
        return []
    try:
        vector = [float(value) for value in values]
    except (OverflowError, ValueError):
        return []
    return vector if all(math.isfinite(value) for value in vector) else []
