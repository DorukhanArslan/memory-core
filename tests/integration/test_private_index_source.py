"""Compare session-local reads with physical publication in the persistent search index."""

import json

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.session_catalog import MemorySessionCatalog


def test_private_sessions_stay_out_of_sqlite_on_reopen(tmp_path, run_openclaw_probe):
    sessions = [
        {"sessionId": name, "sessionKey": "agent:main:" + key, "marker": marker}
        for name, key, marker in [
            ("public", "dm:public", "publiczephyr"),
            ("dashboard", "dashboard:incognito-private", "dashboardlantern"),
            ("child", "subagent:incognito-private", "childcobalt"),
            ("internal", "internal-session-effects:incognito-private", "internalquartz"),
        ]
    ]
    (tmp_path / "sessions.json").write_text(json.dumps(sessions))
    run_openclaw_probe(tmp_path, "extensions/memory-core/src/memory", "openclaw_private_index.probe.ts",
                       PRIVATE_INDEX_DIR=str(tmp_path))
    native = json.loads((tmp_path / "result.json").read_bytes())
    root = tmp_path / "workspace"
    root.mkdir()
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite")
    markers = []
    for row in sessions:
        sid, key, marker = row["sessionId"], row["sessionKey"], row["marker"]
        catalog.upsert_session(key, {"sessionId": sid, "updatedAt": 1})
        catalog.append_message(sid, {"role": "user", "content": marker, "timestamp": 2}, session_key=key)
        assert any(event.get("message", {}).get("content") == marker
                   for event in catalog.read_transcript(sid, session_key=key).events)
        markers.append(marker)
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))

    def open_memory():
        return Memory.from_workspace(root, config=config, initialize=False, reindex=False, session_catalog=catalog)

    def snapshot(store):
        rows = store.read_published_index()
        with store.connect() as db:
            return {
                **{table: sorted({row["path"] for row in rows[table] if row["source"] == "sessions"})
                   for table in ("sources", "chunks")},
                "keywords": {term: [row[0] for row in db.execute(
                    "SELECT c.path FROM chunks_fts JOIN chunks c ON chunks_fts.id=c.id "
                    "WHERE chunks_fts MATCH ? AND c.source='sessions' ORDER BY c.path", (term,),
                )] for term in markers},
            }

    memory = open_memory()
    memory.store.reindex(memory.workspace, force=True)
    first = snapshot(memory.store)
    memory = open_memory()
    persisted = snapshot(memory.store)
    memory.store.reindex(memory.workspace, force=True)
    observed = {"visible": markers, "first": first, "persisted": persisted, "rebuilt": snapshot(memory.store)}
    public = ["sessions/main/public.jsonl"]
    expected = {"sources": public, "chunks": public,
                "keywords": {term: public if term == "publiczephyr" else [] for term in markers}}
    assert observed == native == {"visible": markers, "first": expected, "persisted": expected, "rebuilt": expected}
