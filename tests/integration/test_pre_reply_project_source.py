"""Observe project facts in a real model request and the tagged pre-reply hook."""
import asyncio
import json
import threading

from memory_remains import FeatureFlags, HostKit, Memory, MemoryConfig, SessionState
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.host import HostModelResult, HostSessionRunner
from memory_remains.session_catalog import MemorySessionCatalog

KEYS = ["example.org/Alpha", "example.org/Beta"]
NOTE = "\n".join([
    "# Facts", "- Global fact.", "- Alpha fact. <!-- importance: 7 --> <!-- project: example.org/Alpha -->",
    "- Shared fact. <!-- importance: 9 --> <!-- project: example.org/Alpha; example.org/Beta -->",
    "- Foreign fact. <!-- importance: 10 --> <!-- project: example.org/Foreign -->",
    "- Broken fact. <!-- project: example.org/Beta< -->",
    "- " + "🧠" * 380 + " <!-- importance: 1 --> <!-- project: example.org/Alpha -->",
    *[f"- Detail {index}. " + "x" * 480 + " <!-- project: example.org/Alpha -->" for index in range(6)],
]) + "\n"


def seed(root):
    root.mkdir()
    (root / "memory").mkdir()
    (root / "MEMORY.md").write_text(NOTE)
    (root / "USER.md").write_text("- Profile fact. <!-- project: example.org/Alpha -->\n")
    (root / "memory" / "daily.md").write_text("- Daily fact. <!-- project: example.org/Alpha -->\n")


def observe(tmp_path, monkeypatch):
    root = tmp_path / "sdk"
    seed(root)
    config = MemoryConfig(workspace_dir=root, flags=FeatureFlags(vector_search=False))
    ledger = MemoryArtifactProvenanceStore(tmp_path / "origins.sqlite")
    memory = Memory.from_workspace(root, initialize=False, config=config, artifact_provenance=ledger)
    memory.store.reindex(memory.workspace)
    session = SessionState.new(session_key="agent:main:main", session_id="project")
    observed = []
    for keys in [[], KEYS[:1], KEYS]:
        kit = HostKit(memory, active_project_keys=keys)
        observed.append(kit.before_turn(session, ensure=False).project_memory)
    assert observed[0] == ""
    assert "Alpha fact." in observed[1] and "Shared fact." not in observed[1]
    assert observed[2].index("Shared fact.") < observed[2].index("Alpha fact.")
    assert len(observed[2].encode("utf-16-le")) // 2 <= 2_000
    assert "Detail 5." not in observed[2]
    assert "…" in observed[2] and "Source: MEMORY.md#L" in observed[2]
    assert all(text not in observed[2] for text in ["Foreign", "Broken", "Profile", "Daily", "<!--"])
    assert not kit.before_turn(session, ensure=False, allow_project_recall=False).project_memory
    for kind in ["group", "channel", "subagent", "cron"]:
        other = SessionState.new(session_key=f"agent:main:{kind}:other", session_id="other", kind=kind)
        assert not kit.before_turn(other, ensure=False).project_memory
    release, finished = threading.Event(), threading.Event()
    candidates = memory.store.project_memory_candidates

    def slow(keys):
        assert release.wait(8)
        try:
            return candidates(keys)
        finally:
            finished.set()

    with monkeypatch.context() as patch:
        patch.setattr(memory.store, "project_memory_candidates", slow)
        try:
            timed = kit.before_turn(session, ensure=False).project_memory
        finally:
            release.set()
        assert finished.wait(5)
    recovered = kit.before_turn(session, ensure=False).project_memory
    assert timed == "" and recovered == observed[2]

    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    runner = HostSessionRunner.open(root, catalog=catalog, session=session, config=config,
                                    active_project_keys=KEYS, seed_bootstrap=False, artifact_provenance=ledger)
    async def model(turn):
        assert recovered.strip() in turn.model_request()["systemPrompt"]
        assert recovered.strip() in turn.context.system_prompt
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}]})
        return HostModelResult()
    outcome = asyncio.run(runner.run_turn("Show the active projects", execute=model))
    assert not outcome.failures
    assert "## Project Memory" not in json.dumps(catalog.read_transcript(session.session_id).events)
    quarantined_note = NOTE + "- Later change.\n"
    (root / "MEMORY.md").write_text(quarantined_note)
    ledger.record_write(workspace_dir=root, relative_path="MEMORY.md", content_before=NOTE,
                        content_after=quarantined_note, origin_class="untrusted", observed_at=123)
    memory.store.reindex(memory.workspace, force=True)
    quarantined = kit.before_turn(session, ensure=False).project_memory
    assert quarantined == ""
    (root / "MEMORY.md").unlink()
    assert not kit.before_turn(session, ensure=False).project_memory
    return {"observed": observed, "timed": timed, "recovered": recovered, "quarantined": quarantined}


def test_project_recall_model_request_and_deadline(tmp_path, monkeypatch):
    observe(tmp_path, monkeypatch)


def test_global_session_recall_uses_the_configured_agent(tmp_path):
    root = tmp_path / "sdk"
    seed(root)
    config = MemoryConfig(root, agent_id="work", flags=FeatureFlags(vector_search=False))
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite", agent_id=config.agent_id)
    session = SessionState.new(session_key="global", session_id="shared")
    runner = HostSessionRunner.open(
        root, config=config, catalog=catalog, session=session, active_project_keys=KEYS, seed_bootstrap=False
    )
    runner.kit.memory.store.reindex(runner.kit.memory.workspace)
    foreign = SessionState.new(session_key="agent:other:main", session_id="foreign")
    assert not runner.kit.before_turn(foreign, ensure=False).project_memory
    prompts = []

    async def model(turn):
        prompts.append(turn.model_request()["systemPrompt"])
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}]})
        return HostModelResult()

    for owner in (False, True):
        outcome = asyncio.run(runner.run_turn("Show my project", execute=model, sender_is_owner=owner))
        assert not outcome.failures
    assert ["## Project Memory" in prompt for prompt in prompts] == [False, True]
    assert "Alpha fact." in prompts[1]


def test_pre_reply_project_against_openclaw(tmp_path, monkeypatch, run_openclaw_probe):
    seed(tmp_path / "native")
    (tmp_path / "fixture.json").write_text(json.dumps({"keys": KEYS}))
    run_openclaw_probe(tmp_path, "extensions/memory-core/src/memory", "openclaw_project_recall.probe.ts",
                       PROJECT_CASE_DIR=str(tmp_path))
    assert observe(tmp_path, monkeypatch) == json.loads((tmp_path / "native.json").read_bytes())
