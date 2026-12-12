"""Observe reminder receipts, context, expiry and sender/channel isolation."""

import json

from memory_core import FeatureFlags, MemoryConfig, SessionState
from memory_core.host import HostKit
from memory_core.standing_intents import IntentAudience

START = 1_800_000_000_000
OWNER = {"provider": "chat", "accountId": "work", "conversationId": "room", "senderId": "alice"}
ACTORS = {
    "owner": OWNER,
    "peer": {**OWNER, "senderId": "bob"},
    "other-room": {**OWNER, "conversationId": "other"},
    "other-account": {**OWNER, "accountId": "private"},
}

STEPS = [
    {
        "action": "create",
        "time": 0,
        "label": "review",
        "params": {
            "scope": "conversation",
            "description": "Review the timetable.",
            "triggerKeywords": ["Schedule", "schedule"],
            "cooldownSeconds": 2,
            "maxFires": 2,
        },
    },
    {
        "action": "create",
        "time": 1,
        "label": "tea",
        "params": {"description": "Bring the tea.", "triggerKeywords": ["茶葉"], "maxFires": 1},
    },
    {
        "action": "create",
        "time": 2,
        "label": "short",
        "params": {
            "description": "Read the report.",
            "triggerKeywords": ["capsule"],
            "expiresAt": "2027-01-15T08:00:01Z",
        },
    },
    {
        "action": "create",
        "time": 3,
        "label": "cancelled",
        "params": {"description": "Cancel this reminder.", "triggerKeywords": ["zebra"]},
    },
    {"action": "list", "time": 4},
    {"action": "reopen", "time": 5},
    *[
        {"action": "match", "time": 6, "actor": who, "text": "schedule"}
        for who in ("peer", "other-room", "other-account")
    ],
    {"action": "match", "time": 7, "text": "reschedule"},
    {"action": "match", "time": 8, "text": "Check the schedule."},
    {"action": "match", "time": 9, "text": "新しい茶葉です。"},
    {"action": "match", "time": 2007, "text": "schedule"},
    {"action": "match", "time": 2008, "text": "schedule"},
    {"action": "cancel", "time": 2010, "label": "cancelled"},
    {"action": "cancel", "time": 2011, "label": "cancelled"},
    {"action": "list", "time": 2012},
]


def test_ordinary_reminder_lifecycle(tmp_path, run_openclaw_probe):
    workspace = tmp_path / "workspace"
    cfg = MemoryConfig(workspace, flags=FeatureFlags(vector_search=False))
    state = SessionState.new(session_id="source", session_key="agent:main:chat:direct:alice")
    now = START

    def open_kit():
        return HostKit.open(workspace, config=cfg, now_ms=lambda: now)

    kit = open_kit()
    observed = []
    names = {}
    ids = {}

    def normalized(record):
        return {**record, "id": names[record["id"]]}

    for step in STEPS:
        actor = ACTORS[step.get("actor", "owner")]
        audience = IntentAudience(
            actor["provider"], actor["senderId"], actor["conversationId"], actor["accountId"]
        )
        now = START + step["time"]
        call = kit.dispatcher(state, intent_audience=audience)
        action = step["action"]
        if action == "reopen":
            kit = open_kit()
        elif action == "create":
            result = call("intent", {"action": "create", **step["params"]})
            rec = result["intent"]
            names[rec["id"]] = step["label"]
            ids[step["label"]] = rec["id"]
            observed.append({**result, "intent": normalized(rec)})
        elif action == "match":
            # Inspect the same records claimed by the prompt hook, before a second call can change them.
            from memory_core.standing_intents import render_standing_intents

            rows = kit._intents.match(step["text"], audience, now)
            observed.append(
                {"records": [normalized(r) for r in rows], "context": render_standing_intents(rows)}
            )
        elif action == "list":
            observed.append([normalized(r) for r in call("intent", {"action": "list"})["intents"]])
        else:
            result = call("intent", {"action": "cancel", "id": ids[step["label"]]})
            observed.append(
                {**result, "intent": normalized(result["intent"]) if result["intent"] else None}
            )
    assert [r["status"] for r in observed[-1]] == ["done", "done", "expired", "cancelled"]
    (tmp_path / "fixture.json").write_text(
        json.dumps({"actors": ACTORS, "steps": STEPS, "start": START})
    )
    run_openclaw_probe(
        tmp_path,
        "extensions/memory-core/src",
        "openclaw_intents.probe.ts",
        INTENT_CASE_DIR=str(tmp_path),
        OPENCLAW_STATE_DIR=str(tmp_path / "state"),
    )
    native = json.loads((tmp_path / "observed.json").read_bytes())
    assert observed == native
