"""Compare Unicode chunk boundaries and the SQLite rows visible to a fresh reader."""

import json
import sqlite3

from memory_remains import Memory, MemoryConfig
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.index.chunking import chunk_markdown


def test_chunking_and_external_file_changes(tmp_path, run_openclaw_probe):
    notes, renamed = "memory/a.md", "memory/renamed.md"
    steps = [
        {"action": "write", "file": notes, "text": "Glacier evidence."},
        {"action": "write", "file": "MEMORY.md", "text": "# Local facts\n- Persistent compass.\n"},
        {"action": "write", "file": notes, "text": "Volcano evidence."},
        {"action": "rename", "file": notes, "to": renamed},
        {"action": "delete", "file": renamed},
        {"action": "reopen"},
    ]
    terms = ["glacier", "volcano", "compass"]
    boundaries = [
        {"text": text, "tokens": 8, "overlap": 2, "perEntry": per_entry}
        for text in (
            "",
            "alpha\r\n\n" + "x" * 63,
            "# Board\n- One.\n  Continued.\n- Two.\n",
            "科🧠𠀀" * 24,
        )
        for per_entry in (False, True)
    ]
    chunks = [
        [
            [row.start_line, row.end_line, row.entry_start_line, row.entry_end_line, row.text]
            for row in chunk_markdown(
                notes, case["text"], target_tokens=8, overlap_tokens=2, per_entry=case["perEntry"]
            )
        ]
        for case in boundaries
    ]
    sdk = tmp_path / "sdk" / "workspace"
    native = tmp_path / "native"
    for workspace in (sdk, native / "workspace"):
        (workspace / "memory").mkdir(parents=True)
    config = MemoryConfig(sdk)

    def open_memory():
        return Memory.from_workspace(
            sdk,
            config=config,
            embedding_provider=FakeEmbeddingProvider(),
            initialize=False,
            reindex=False,
        )

    memory = open_memory()
    published = []
    for step in steps:
        action = step["action"]
        if action == "write":
            (sdk / step["file"]).write_bytes(step["text"].encode())
        elif action == "rename":
            (sdk / step["file"]).rename(sdk / step["to"])
        elif action == "delete":
            (sdk / step["file"]).unlink()
        if action == "reopen":
            memory = open_memory()
        else:
            memory.store.reindex(memory.workspace, force=True)
        with memory.store.connect() as db:
            db.row_factory = sqlite3.Row
            rows = [
                dict(row)
                for row in db.execute(
                    "SELECT path,start_line,end_line,text FROM chunks WHERE source='memory' ORDER BY path,start_line,end_line,text"
                )
            ]
            hits = [
                [
                    r[0]
                    for r in db.execute(
                        "SELECT DISTINCT c.path FROM chunks_fts JOIN chunks c ON c.id=chunks_fts.id WHERE chunks_fts MATCH ? AND c.source='memory' ORDER BY c.path",
                        (term,),
                    )
                ]
                for term in terms
            ]
        published.append({"rows": rows, "hits": hits})
    assert published[2]["hits"] == [[], [notes], ["MEMORY.md"]]
    assert published[3]["hits"] == [[], [renamed], ["MEMORY.md"]]
    assert published[4]["hits"] == [[], [], ["MEMORY.md"]]
    assert published[-1] == published[-2]
    (native / "fixture.json").write_text(
        json.dumps({"boundaries": boundaries, "steps": steps, "terms": terms})
    )
    run_openclaw_probe(
        native,
        "extensions/memory-core/src/memory",
        "openclaw_index_files.probe.ts",
        INDEX_CASE_DIR=str(native),
        OPENCLAW_STATE_DIR=str(native / "state"),
    )
    result = json.loads((native / "result.json").read_bytes())
    assert chunks == result["chunks"]
    assert published == result["published"]
