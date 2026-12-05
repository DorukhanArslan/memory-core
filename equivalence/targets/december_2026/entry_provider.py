"""Verify the registered provider fragments from both real indexes and callback receipts."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory

from equivalence.entry_provenance_evidence import _require as require, _same as same
from equivalence.targets.december_2026.file_chunks import decode_chunks, file_bytes


def _camel(key):
    first, *rest = key.split("_")
    return first + "".join(word.title() for word in rest)


def _physical_state(table, *, native):
    def project(name, columns, order):
        values = ({_camel(k): row[k] for k in columns.split()} for row in table(name))
        return sorted(values, key=lambda row: tuple(row[k] for k in order.split()))

    provenance = project("memory_index_chunk_provenance", "chunk_id origin_class session_kind observed_at supersedes_key", "chunkId")
    recall = project("memory_index_chunk_recall_metadata", "chunk_id importance triggers project_key", "chunkId")
    chunks = project("memory_index_chunks" if native else "chunks", "id path source start_line end_line text embedding", "id")
    if native:
        details = [{"chunkId": row.pop("id"), **row} for row in
                   project("memory_index_chunks", "id hash model updated_at", "id")]
    else:
        details = project("memory_index_chunk_details", "chunk_id hash model updated_at", "chunkId")
    for chunk, detail, origin, annotation in zip(chunks, details, provenance, recall, strict=True):
        require(chunk["id"] == detail["chunkId"] == origin["chunkId"] == annotation["chunkId"], "Unbound stored fragment")
        encoded = chunk["embedding"]
        chunk["embedding"] = list(struct.unpack("<" + "d" * (len(encoded) // 8), encoded)) if native else json.loads(encoded)
        chunk.update({k: v for k, v in detail.items() if k != "chunkId"})
        chunk.update(provenance={k: v for k, v in origin.items() if k != "chunkId"},
                     recall={k: v for k, v in annotation.items() if k != "chunkId"})
    if native:
        fts = project("memory_index_chunks_fts", "id text path source start_line end_line model", "id text")
    else:
        fts = project("chunks_fts", "id text", "id text")
        by_id = {chunk["id"]: chunk for chunk in chunks}
        for row in fts:
            row.update({k: by_id[row["id"]][k] for k in ("path", "source", "startLine", "endLine", "model")})
    return {
        "chunks": chunks, "details": details, "provenance": provenance, "recall": recall, "fts": fts,
        "paths": project("memory_index_paths_fts" if native else "paths_fts", "path source", "source path"),
        "sources": project("memory_index_sources" if native else "memory_core_index_sources", "path source hash mtime size", "source path"),
    }


def validate(case, public, evidence, sdk_raw):
    value, raw = case["input"], evidence["diagnostic"]
    same(raw["input"], value, "Wrong reference provider fixture")
    same(sdk_raw["input"], value, "Wrong SDK provider fixture")
    require(raw["published"] is True and sdk_raw["config"]["openclaw_version"] == "v2026.12.3", "Wrong provider version or publication")
    require(any(worker["pid"] == raw["pid"] and worker["nowMs"] == value["nowMs"] and
                {"openclaw/dist/manager-publication.worker-C_02LFum.mjs", "openclaw/dist/manager-index-metadata-vtMW5hMJ.mjs"}
                <= set(worker["modules"]) for worker in evidence["workers"]), "Missing December publication worker")
    request, prepared = raw["request"], raw["prepared"]
    entry = request["entry"]
    expected_hash = sha256(value["content"].encode()).hexdigest()
    require(entry["hash"] == prepared["contentHash"] == public["contentHash"] == expected_hash, "Wrong source bytes")
    same(request, {"entry": entry, "content": value["content"], "source": "memory",
                   "pathClassification": {"curatedRoot": True, "originClass": "agent"},
                   **{k: value[k] for k in ("provider", "chunking", "hardMaxInputTokens")}}, "Wrong original prepare request")
    require(entry["mtimeMs"] == value["mtimeMs"] and entry["path"] == value["path"] and
            entry["absPath"] == str(Path(raw["workspace"]) / value["path"]) and entry["size"] == len(value["content"].encode()),
            "Unbound provider file")
    same(raw["preparationChecks"], [entry], "Publication owner did not recheck the immutable file")
    same(raw["header"], {"entry": {k: entry[k] for k in ("path", "hash", "mtimeMs", "size")}, "source": "memory",
                         "model": value["provider"]["model"], "now": value["nowMs"], "vectorReady": False}, "Wrong header")
    chunks = prepared["chunks"]
    texts = [chunk["text"] for chunk in chunks]
    call = {"inputs": texts, "result": [value["embeddingVector"] for _ in texts]}
    same(raw["providerCalls"], [{**call, "options": {"inputType": "document"}}], "Incomplete original provider call")
    same(sdk_raw["providerCalls"], [call], "Wrong SDK embedding inputs or vectors")
    files = raw["databaseFiles"]
    require("" in files and set(files) <= {"", "-wal"}, "Incomplete provider database image")
    pieces = decode_chunks(evidence["fileChunks"])
    with TemporaryDirectory() as temporary:
        database = Path(temporary) / "index.sqlite"
        for suffix, record in files.items():
            Path(str(database) + suffix).write_bytes(file_bytes(record, pieces))
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
            require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "Corrupt provider SQLite image")
            db.row_factory = sqlite3.Row
            state = _physical_state(lambda name: db.execute(f'SELECT * FROM "{name}"'), native=True)
    same(state, raw["liveState"], "Reopened provider database changed")
    sdk_snapshot, = sdk_raw["snapshots"]
    sdk_tables = {table["name"]: table["rows"] for table in sdk_snapshot["physical"]["tables"]}
    same(_physical_state(sdk_tables.__getitem__, native=False), sdk_snapshot["state"], "SDK physical provider rows changed")
    same(sdk_snapshot["state"], state, "SDK and native durable indexes differ")
    fragments = []
    sdk_preparation, = sdk_raw["preparations"]
    for chunk, sdk_chunk in zip(chunks, sdk_preparation["result"], strict=True):
        fields = ("text", "startLine", "endLine", "entryStartLine", "entryEndLine")
        same({k: chunk[k] for k in fields}, {_camel(k): sdk_chunk[k] for k in
             ("text", "start_line", "end_line", "entry_start_line", "entry_end_line")}, "Unbound prepared SDK entry")
        row, = [r for r in state["chunks"] if all(r[k] == chunk[k] for k in ("startLine", "endLine", "text", "hash"))]
        same(row["recall"], {k: chunk[k] for k in ("importance", "triggers", "projectKey")}, "Lost entry recall metadata")
        same(row["provenance"], {"supersedesKey": None, **chunk["provenance"]}, "Lost entry provenance")
        same(row["embedding"], value["embeddingVector"], "Stored vector differs from the actual provider result")
        fragments.append({k: chunk[k] for k in fields + ("hash",)} | {k: row[k] for k in ("id", "recall", "provenance")})
    same(public, {"provider": "none", "contentHash": expected_hash, "fragments": fragments, "state": state},
         "Public provider result differs from preparation and the reopened index")
