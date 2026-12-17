"""Compare measured request budgets, exact limits and recovery after a tool action."""

import asyncio
import json

from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.compaction_replay import ReplayModel
from memory_remains.host import HostSessionRunner, ProviderTurnExecutor
from memory_remains.overflow_recovery import decide_provider_overflow_recovery
from memory_remains.preemptive_compaction import (
    estimate_llm_boundary_token_pressure,
    fixed_and_pending_request_tokens,
)
from memory_remains.session_catalog import MemorySessionCatalog

CASES = [
    {"name": "below", "fixed": 1199, "pending": 1199},
    {"name": "fixed at limit", "fixed": 1200, "pending": 0},
    {"name": "pending at limit", "fixed": 28, "pending": 1200},
    {"name": "fixed wins", "fixed": 1300, "pending": 1500},
    {"name": "already executed", "fixed": 28, "pending": 1200, "unsafe": True},
    {"name": "mid-turn continuation", "fixed": 28, "pending": 1200, "mid": True},
    {"name": "unshrinkable after tool", "fixed": 1200, "pending": 1200, "unsafe": True},
]
REQUESTS = [
    {"system": "", "tools": [], "prompt": ""},
    {"system": "Keep citations.", "tools": [], "prompt": "Use 同一 and 1234567 with a short note."},
    {
        "system": "Only this workspace.",
        "tools": [
            {
                "name": "find",
                "description": "Look up a stored note.",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
            }
        ],
        "prompt": "a0_b1/" * 145,
    },
]


def test_fixed_and_pending_limits(tmp_path, run_openclaw_probe):
    estimates = [
        list(fixed_and_pending_request_tokens(r["system"], r["tools"], r["prompt"]))
        for r in REQUESTS
    ]
    rows = []
    for row in CASES:
        decision = decide_provider_overflow_recovery(
            error_text="Context window exceeded: requested 12000 tokens",
            context_tokens=1000,
            overflow_compaction_attempts=0,
            attempt_compaction_count=1,
            fixed_request_tokens=row["fixed"],
            pending_input_tokens=row["pending"],
            preflight_source="mid-turn" if row.get("mid") else None,
            current_attempt_replay_safe=not row.get("unsafe"),
            had_potential_side_effects=bool(row.get("unsafe")),
        )
        rows.append(
            [
                row["name"],
                "retry" if decision.should_retry else "surface",
                decision.user_visible_error_text,
                decision.continue_from_current_transcript,
                decision.next_overflow_compaction_attempts,
            ]
        )
    assert [row[0] for row in rows if row[1] == "retry"] == [
        "below",
        "already executed",
        "mid-turn continuation",
    ]
    fragment = {"role": "assistant", "responseId": "r1", "content": []}
    measured = {**fragment, "usage": {"contextUsage": {"state": "available", "totalTokens": 900}}}
    cli = {"role": "assistant", "api": "cli", "content": []}
    tool = {"role": "toolResult", "toolName": "read", "content": [{"type": "text", "text": "ok"}]}
    histories = [
        [measured, cli],
        [measured, {**cli, "usage": {}}],
        [fragment, tool, measured],
        [tool, {**fragment, "responseId": "r2"}, tool, measured],
    ]
    pressure = [
        estimate_llm_boundary_token_pressure(messages=history, prompt="continue")
        for history in histories
    ]
    (tmp_path / "limits.json").write_text(
        json.dumps({"requests": REQUESTS, "cases": CASES, "histories": histories})
    )
    run_openclaw_probe(
        tmp_path,
        "src/agents/embedded-agent-runner",
        "openclaw_overflow_limits.probe.ts",
        OVERFLOW_LIMIT_DIR=str(tmp_path),
    )
    assert {"estimates": estimates, "rows": rows, "pressure": pressure} == json.loads(
        (tmp_path / "native.json").read_bytes()
    )


def test_provider_rejection_keeps_the_input_and_does_not_replay_it(tmp_path):
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite")
    key = "agent:main:main"
    runner = HostSessionRunner.open(
        tmp_path,
        catalog=catalog,
        session=SessionState.new(session_key=key, session_id="owner"),
        config=MemoryConfig(workspace_dir=tmp_path, flags=FeatureFlags(vector_search=False)),
        seed_bootstrap=False,
    )
    catalog.upsert_session(key, {"sessionId": "owner"})
    catalog.append_message(
        "owner", {"role": "user", "content": "Keep my previous work."}, session_key=key
    )

    calls = []

    async def reject(request):
        calls.append(request)
        raise RuntimeError("Context window exceeded: requested 12000 tokens")

    async def unexpected(_):
        raise AssertionError("An unshrinkable pending message cannot use the model or summarizer")

    model = ReplayModel("openai", "openai-responses", "fixture")
    before = list(catalog.read_transcript("owner").events)
    outcome = asyncio.run(
        runner.run_turn(
            "Large pending message. " * 4500,
            request_id="too-large",
            execute=ProviderTurnExecutor(model, 16000, reject, unexpected),
        )
    )
    assert not outcome.failures and len(calls) == 1
    assert len(outcome.payloads) == 1 and "on its own" in outcome.payloads[0]["text"]
    after = list(catalog.read_transcript("owner").events)
    assert after[: len(before)] == before
    assert sum(event.get("id") == "too-large:user" for event in after) == 1
    assert not any(event.get("type") == "compaction" for event in after)
