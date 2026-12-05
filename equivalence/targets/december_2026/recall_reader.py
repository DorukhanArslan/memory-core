"""Compare all recall operations to the real SQLite stores, source files and recorded SDK calls."""

from base64 import b64decode, b64encode
import gzip
import hashlib
import json
import zlib

from equivalence.forget_lineage_evidence import physical_snapshot
from equivalence.forget_lineage_outcomes_evidence import _files, _relative, _sdk_physical
from equivalence.recall_signals import validate_case
from equivalence.recall_signals_evidence import _operations
from equivalence.recall_signals_sdk import run_recall_signals

VERSION = "v2026.12.3"


def observe_sdk(case, temporary):
    directory = temporary / case["id"]
    result = run_recall_signals(case["input"], evidence_directory=directory, openclaw_version=VERSION)
    (raw,) = json.loads((directory / "python-raw.json").read_bytes())
    snapshots = []
    for capture in _sdk_physical(raw, directory):
        data = json.dumps(capture, ensure_ascii=True, separators=(",", ":")).encode()
        snapshots.append({"encoding": "gzip-json-base64", "uncompressedBytes": len(data),
                          "sha256": hashlib.sha256(data).hexdigest(),
                          "data": b64encode(gzip.compress(data, mtime=0)).decode()})
    return result, {"callsAndFiles": raw, "snapshots": snapshots}


def validate_pair(case, native, sdk, native_raw, sdk_raw):
    validate_case(case)
    raw = sdk_raw["callsAndFiles"]
    if not native_raw["closed"] or not raw["closed"]:
        raise ValueError("The recall owners did not settle and close")
    # A live WAL accumulates previous pages. Check every byte from lossless 64 KiB
    # chunks while retaining only one state file per physical observation in memory.
    chunks = {}
    for key, encoded in native_raw["chunks"].items():
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        chunk = decoder.decompress(b64decode(encoded, validate=True), 65537)
        if (not decoder.eof or decoder.unused_data or decoder.unconsumed_tail or len(chunk) > 65536
                or hashlib.sha256(chunk).hexdigest() != key):
            raise ValueError("Invalid native recall file chunk")
        chunks[key] = chunk

    def native_files(snapshot):
        files = {}
        for name, record in snapshot["files"].items():
            pieces = [chunks[k] for k in record["chunks"]]
            content = b"".join(pieces)
            if len(content) != record["size"] or hashlib.sha256(content).hexdigest() != record["sha256"]:
                raise ValueError("Native recall file size or digest changed")
            files[_relative(name)] = content
        return files

    for side, public, captures, is_native, file_reader in (
        (native_raw, native, native_raw["physical"], True, native_files),
        (raw, sdk, sdk_raw["snapshots"], False, _files),
    ):
        _operations(case, side, public, [physical_snapshot(s) for s in captures], is_native,
                    openclaw_version=VERSION, file_reader=file_reader)
