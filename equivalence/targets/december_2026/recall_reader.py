"""Compare all recall operations to the real SQLite stores, source files and recorded SDK calls."""

from base64 import b64encode
import gzip
import hashlib
import json

from equivalence.forget_lineage_evidence import physical_snapshot
from equivalence.forget_lineage_outcomes_evidence import _files, _relative, _sdk_physical
from equivalence.recall_signals import validate_case
from equivalence.recall_signals_evidence import _operations
from equivalence.recall_signals_sdk import run_recall_signals
from equivalence.targets.december_2026.file_chunks import decode_chunks, file_bytes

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
    chunks = decode_chunks(native_raw["chunks"])

    def native_files(snapshot):
        return {_relative(name): file_bytes(record, chunks) for name, record in snapshot["files"].items()}

    for side, public, captures, is_native, file_reader in (
        (native_raw, native, native_raw["physical"], True, native_files),
        (raw, sdk, sdk_raw["snapshots"], False, _files),
    ):
        _operations(case, side, public, [physical_snapshot(s) for s in captures], is_native,
                    openclaw_version=VERSION, file_reader=file_reader)
