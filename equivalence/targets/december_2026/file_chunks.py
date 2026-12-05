"""Verify lossless, hashed file pieces shared by the SQLite publication observations."""

from base64 import b64decode
import hashlib
import zlib


def decode_chunks(encoded):
    chunks = {}
    for key, value in encoded.items():
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        piece = decoder.decompress(b64decode(value, validate=True), 65537)
        if (not decoder.eof or decoder.unused_data or decoder.unconsumed_tail or len(piece) > 65536
                or hashlib.sha256(piece).hexdigest() != key):
            raise ValueError("Invalid native file chunk")
        chunks[key] = piece
    return chunks


def file_bytes(record, chunks):
    data = b"".join(chunks[k] for k in record["chunks"])
    if len(data) != record["size"] or hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError("Native file size or digest changed")
    return data
