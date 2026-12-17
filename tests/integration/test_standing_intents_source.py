"""Observe reminder receipts, context, expiry and sender/channel isolation."""

import json

from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.host import HostKit
from memory_remains.standing_intents import IntentAudience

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


def compare_lifecycle(tmp_path, run_openclaw_probe, steps):
    workspace = tmp_path / "workspace"
    now = START

    def open_kit(agent):
        cfg = MemoryConfig(workspace, agent_id=agent, flags=FeatureFlags(vector_search=False))
        return HostKit.open(workspace, config=cfg, now_ms=lambda: now)

    kits = {}
    observed = []
    names = {}
    ids = {}

    def normalized(record):
        return {**record, "id": names[record["id"]]}

    for step in steps:
        agent = step.get("agent", "main")
        if agent not in kits:
            kits[agent] = open_kit(agent)
        kit = kits[agent]
        actor = ACTORS[step.get("actor", "owner")]
        audience = IntentAudience(
            actor["provider"], actor["senderId"], actor["conversationId"], actor["accountId"]
        )
        now = START + step["time"]
        state = SessionState.new(
            session_id="source", session_key=f"agent:{agent}:chat:direct:{audience.sender_id}"
        )
        call = kit.dispatcher(state, intent_audience=audience)
        action = step["action"]
        if action == "reopen":
            kits.clear()
        elif action == "create":
            result = call("intent", {"action": "create", **step["params"]})
            rec = result["intent"]
            names[rec["id"]] = step["label"]
            ids[step["label"]] = rec["id"]
            observed.append({**result, "intent": normalized(rec)})
        elif action == "match":
            # Inspect the same records claimed by the prompt hook, before a second call can change them.
            from memory_remains.standing_intents import render_standing_intents

            rows = kit._intents.match(step["text"], audience, now)
            observed.append(
                {"records": [normalized(r) for r in rows], "context": render_standing_intents(rows)}
            )
        elif action == "list":
            observed.append(
                [
                    normalized(r)
                    for r in call("intent", {"action": "list", **step.get("params", {})})["intents"]
                ]
            )
        else:
            result = call("intent", {"action": "cancel", "id": ids[step["label"]]})
            observed.append(
                {**result, "intent": normalized(result["intent"]) if result["intent"] else None}
            )
    (tmp_path / "fixture.json").write_text(
        json.dumps({"actors": ACTORS, "steps": steps, "start": START})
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
    return observed


def test_ordinary_reminder_lifecycle(tmp_path, run_openclaw_probe):
    observed = compare_lifecycle(tmp_path, run_openclaw_probe, STEPS)
    assert [r["status"] for r in observed[-1]] == ["done", "done", "expired", "cancelled"]


def test_agent_wide_management_and_sender_scoped_firing(tmp_path, run_openclaw_probe):
    steps = [
        {
            "action": "create",
            "label": "alice",
            "params": {"description": "Bring the book.", "triggerKeywords": ["book"]},
        },
        {
            "action": "create",
            "label": "bob",
            "actor": "peer",
            "params": {"description": "Bring the map.", "triggerKeywords": ["map"]},
        },
        {"action": "reopen"},
        {"action": "list", "actor": "peer", "params": {"status": "armed"}},
        {"action": "list", "actor": "other-account"},
        {"action": "list", "agent": "other"},
        {"action": "cancel", "agent": "other", "label": "alice"},
        {"action": "match", "actor": "peer", "text": "book"},
        {"action": "match", "text": "map"},
        {"action": "match", "text": "book"},
        {"action": "cancel", "actor": "peer", "label": "alice"},
        {"action": "cancel", "label": "bob"},
        {"action": "reopen"},
        {"action": "list", "actor": "peer", "params": {"status": "cancelled"}},
        {"action": "cancel", "actor": "peer", "label": "alice"},
    ]
    observed = compare_lifecycle(
        tmp_path, run_openclaw_probe, [{**step, "time": i} for i, step in enumerate(steps)]
    )
    (
        alice,
        bob,
        peer_list,
        account_list,
        other_list,
        other_cancel,
        peer_match,
        owner_match,
        own_match,
        peer_cancel,
        owner_cancel,
        final_list,
        repeated,
    ) = observed
    assert peer_list == account_list == [alice["intent"], bob["intent"]]
    assert other_list == [] and other_cancel == repeated == {"cancelled": False, "intent": None}
    assert peer_match["records"] == owner_match["records"] == []
    assert [r["id"] for r in own_match["records"]] == ["alice"]
    assert peer_cancel["cancelled"] and owner_cancel["cancelled"]
    assert final_list == [peer_cancel["intent"], owner_cancel["intent"]]
