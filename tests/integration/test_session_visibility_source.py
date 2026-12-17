"""Check which live and archived session hits a caller can see."""

import json

from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_visibility import (
    SessionVisibilityContext,
    SessionVisibilityPolicy,
    filter_memory_search_hits_by_session_visibility,
)

OWNER = "agent:main:telegram:direct:bob"
PEER = "agent:main:telegram:direct:alice"
NOW = 1_800_000_000_000


def test_visibility_for_current_and_archived_hits(tmp_path, run_openclaw_probe):
    entries = {
        key: {"sessionId": sid, "updatedAt": NOW, "chatType": "direct"}
        for key, sid in [(OWNER, "bob"), (PEER, "alice")]
    }
    archives = [
        {
            "archiveName": f"past-{name}.jsonl.{reason}.2026-12-10T12-00-00.000Z",
            "agentId": "main",
            "sessionId": "past-" + name,
            "sessionKey": key,
            "createdAt": NOW,
        }
        for name, key, reason in [
            ("bob", OWNER, "reset"),
            ("removed", OWNER, "deleted"),
            ("alice", PEER, "reset"),
        ]
    ]
    paths = [
        "MEMORY.md",
        "sessions/main/bob.jsonl",
        "sessions/main/alice.jsonl",
        *["sessions/main/" + row["archiveName"] for row in archives],
    ]
    hits = [
        {
            "path": p,
            "source": "sessions" if p.startswith("sessions/") else "memory",
            "startLine": 1,
            "endLine": 1,
            "score": 1,
            "snippet": "Synthetic note.",
        }
        for p in paths
    ]
    recall = {"scope": "same-agent-private", "corpus": "sessions", "anchorSessionKey": OWNER}
    cases = [
        {"name": "anonymous", "visibility": "all"},
        {"name": "bob-self", "visibility": "self", "requester": OWNER},
        {"name": "alice-self", "visibility": "self", "requester": PEER},
        {"name": "agent", "visibility": "agent", "requester": OWNER},
        {"name": "private", "visibility": "self", "requester": OWNER, "recall": recall},
        {
            "name": "recall-child",
            "visibility": "self",
            "requester": OWNER + ":active-memory:123456abcdef",
            "recall": recall,
        },
        {"name": "wrong-anchor", "visibility": "self", "requester": PEER, "recall": recall},
        {
            "name": "shared-alias",
            "visibility": "self",
            "requester": OWNER,
            "recall": recall,
            "alias": [
                "agent:main:telegram:group:shared",
                {"sessionId": "bob", "chatType": "group", "updatedAt": NOW},
            ],
        },
    ]
    catalog = MemorySessionCatalog(tmp_path / "sdk.sqlite", clock_ms=lambda: NOW)
    for key, entry in entries.items():
        catalog.upsert_session(key, entry)
    for record in archives:
        catalog.record_archive(
            record["archiveName"], record["sessionId"], session_key=record["sessionKey"]
        )
    sdk = {}
    for c in cases:
        if "alias" in c:
            catalog.upsert_session(*c["alias"])
        ctx = SessionVisibilityContext.from_catalog(
            catalog, SessionVisibilityPolicy(visibility=c["visibility"])
        )
        visible = filter_memory_search_hits_by_session_visibility(
            hits,
            context=ctx,
            requester_session_key=c.get("requester"),
            agent_id="main",
            conversation_recall=c.get("recall"),
        )
        sdk[c["name"]] = [row["path"] for row in visible]
    assert sdk["anonymous"] == ["MEMORY.md"]
    assert paths[2] not in sdk["bob-self"] and paths[1] not in sdk["alice-self"]
    assert paths[3] in sdk["private"] and paths[4] not in sdk["private"]
    assert sdk["recall-child"] == sdk["private"]
    assert not sdk["wrong-anchor"] and not sdk["shared-alias"]
    (tmp_path / "cases.json").write_text(
        json.dumps({"entries": entries, "archives": archives, "hits": hits, "cases": cases})
    )
    run_openclaw_probe(
        tmp_path,
        "extensions/memory-core/src",
        "openclaw_session_visibility.probe.ts",
        VISIBILITY_CASE_DIR=str(tmp_path),
        OPENCLAW_STATE_DIR=str(tmp_path / "state"),
    )
    assert sdk == json.loads((tmp_path / "observed.json").read_bytes())
