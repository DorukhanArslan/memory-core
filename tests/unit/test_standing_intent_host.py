"""Check the tool and the transient reminder in a normal, authenticated host turn."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json

from memory_core import FeatureFlags, MemoryConfig, SessionState
from memory_core.host import HostKit, HostSessionRunner
from memory_core.session_catalog import MemorySessionCatalog
from memory_core.standing_intents import IntentAudience

NOW = 1_800_000_000_000
ALICE = IntentAudience("chat", "alice", "room")
BOB = IntentAudience("chat", "bob", "room")
CREATE = {
    "action": "create",
    "description": "Bring the blue notebook.",
    "triggerKeywords": ["calendar"],
    "maxFires": 1,
}


def setup(tmp_path):
    cfg = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False))
    kit = HostKit.open(tmp_path, config=cfg, now_ms=lambda: NOW)
    session = SessionState.new(
        session_key="agent:main:chat:direct:alice", session_id="alice-session"
    )
    return cfg, kit, session


def test_reminder_in_the_live_model_request_only(tmp_path):
    cfg, kit, state = setup(tmp_path)
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite", clock_ms=lambda: NOW)

    def runner(session=state):
        return HostSessionRunner.open(
            tmp_path, config=cfg, catalog=catalog, session=session, now_ms=lambda: NOW
        )

    async def create(turn):
        assert "intent" in {spec["name"] for spec in turn.tools}
        turn.record_message(
            {
                "role": "assistant",
                "content": [
                    {"type": "toolCall", "id": "add", "name": "intent", "arguments": CREATE}
                ],
            }
        )
        result = await turn.dispatch_async("add", "intent", CREATE)
        assert result["intent"]["status"] == "armed"
        turn.record_message(
            {"role": "assistant", "content": [{"type": "text", "text": "Reminder set."}]}
        )

    assert asyncio.run(
        runner().run_turn("Set the reminder.", execute=create, intent_audience=ALICE)
    ).ready
    requests = []

    async def inspect(turn):
        request = turn.model_request()
        requests.append(request["messages"])
        assert "<standing_intents>" not in request["systemPrompt"]
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}]})

    peer = SessionState.new(session_id="bob-session", session_key="agent:main:chat:direct:bob")
    for session, actor in ((peer, BOB), (state, ALICE), (state, ALICE)):
        assert asyncio.run(
            runner(session).run_turn("Open the calendar.", execute=inspect, intent_audience=actor)
        ).ready
    assert ["<standing_intents>" in json.dumps(r) for r in requests] == [False, True, False]
    snapshot = catalog.read_transcript(state.session_id, session_key=state.session_key)
    assert "<standing_intents>" not in json.dumps(snapshot.events)
    assert (
        kit.dispatch("intent", {"action": "list"}, session=state, intent_audience=ALICE)["intents"][
            0
        ]["status"]
        == "done"
    )


def test_only_one_worker_claims_the_last_fire_and_private_sessions_do_not_write(tmp_path):
    _, kit, state = setup(tmp_path)
    private = SessionState.new(
        session_id="private", session_key="agent:main:dashboard:incognito-sample"
    )
    assert (
        kit.dispatch("intent", CREATE, session=private, intent_audience=ALICE)["status"] == "error"
    )
    assert not kit._intents.path.exists()
    kit.dispatch("intent", CREATE, session=state, intent_audience=ALICE)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: kit.matching_reminders(state, "calendar", ALICE), range(2))
        )
    assert sorted(bool(r) for r in results) == [False, True]
    assert not kit.matching_reminders(private, "calendar", ALICE)


def test_management_is_bound_to_the_authenticated_creator(tmp_path):
    _, kit, state = setup(tmp_path)
    saved = kit.dispatch("intent", CREATE, session=state, intent_audience=ALICE)["intent"]
    peer = SessionState.new(session_id="bob-session", session_key="agent:main:chat:direct:bob")
    for actor in (BOB, IntentAudience("chat", "alice", "room", account_id="other")):
        call = kit.dispatcher(peer, intent_audience=actor)
        assert call("intent", {"action": "list"}) == {"intents": []}
        assert call("intent", {"action": "cancel", "id": saved["id"]}) == {
            "cancelled": False,
            "intent": None,
        }
    assert kit.dispatcher(state, intent_audience=ALICE)("intent", {"action": "list"})[
        "intents"
    ] == [saved]
