"""A queued user and a provider checkpoint share one foreground admission transaction."""

import asyncio

import pytest

from equivalence.compaction_assembly_inputs import inputs
from equivalence.compaction_assembly_sdk import drive
from memory_remains.compaction_replay import ReplayModel
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import (
    HistoryReplayContext,
    HostSessionRunner,
    ProviderTurnExecutor,
    RuntimePromptInput,
    SessionState,
)
from memory_remains.session_catalog import MemorySessionCatalog


@pytest.mark.parametrize("mode", [
    "queued", "internal-restart", "concurrent-writer", "flush-first", "direct",
    "cancel-before-write", "cancel-after-write", "oversized-input", "summary-failure",
    "suppressed", "suppressed-concurrent", "suppressed-guarded", "suppressed-guarded-write",
    "suppressed-guarded-conflict",
])
def test_queued_checkpoint_recovery_publishes_with_the_foreground_admission(tmp_path, mode):
    async def exercise():
        suppressed = mode.startswith("suppressed")
        guarded = mode.startswith("suppressed-guarded")
        concurrent = mode in {"concurrent-writer", "suppressed-concurrent"}
        seed = inputs()["retained"]
        seed["users"][0] += " Historical orchard record." * 3000
        await drive({"input": seed}, tmp_path, "seed")
        clock = seed["attemptMs"]
        model = ReplayModel("openai", "openai-responses", "gpt-5.4", seed["model"]["baseUrl"])
        key, sid = seed["sessionKey"], seed["sessionId"]
        db, workspace = tmp_path / "catalog.sqlite", tmp_path / "workspace"
        catalog = MemorySessionCatalog(db, clock_ms=lambda: clock)
        queued = {"role": "user", "content": "Queued orchard note", "timestamp": clock - 1}
        catalog.append_message(sid, queued, session_key=key, event_id="external-user", now_ms=clock - 1)
        catalog.append_events(
            sid,
            [
                {
                    "type": "custom",
                    "id": "external-metadata",
                    "parentId": "external-user",
                    "customType": "test-queued-metadata",
                    "data": {"source": "queued"},
                }
            ],
            session_key=key,
        )
        runner = HostSessionRunner.open(
            workspace,
            catalog=catalog,
            session=SessionState.new(session_key=key, session_id=sid),
            config=MemoryConfig(
                workspace_dir=workspace,
                store_path=tmp_path / "index.sqlite",
                flags=FeatureFlags(vector_search=False),
            ),
            seed_bootstrap=False,
            interrupted_publication="openclaw" if guarded else "require-acknowledgment",
            now_ms=lambda: clock,
        )
        requests, summaries = [], []

        async def provider(request):
            requests.append(request)
            return {
                "role": "assistant",
                "api": model.api,
                "provider": model.provider,
                "model": model.id,
                "timestamp": clock,
                "stopReason": "stop",
                "content": [{"type": "text", "text": "Ready."}],
            }

        async def summarize(request):
            if mode in {"flush-first", "direct"}:
                assert checkpoints, "The private checkpoint must settle before the summary request"
            summaries.append(request)
            if mode == "summary-failure":
                raise RuntimeError("The summary provider is unavailable")
            if mode == "suppressed-guarded-conflict":
                other = MemorySessionCatalog(db, clock_ms=lambda: clock)
                entry = other.get_session_entry(key)
                entry["sdkHostLifecycle"]["lastTurnId"] = "independent-owner"
                other.upsert_session(key, entry)
            if concurrent and len(summaries) == 1:
                other = MemorySessionCatalog(db, clock_ms=lambda: clock)
                other.append_message(
                    sid,
                    {"role": "user", "content": "Independent update"},
                    session_key=key,
                    event_id="concurrent",
                    now_ms=clock,
                )
            return "Reviewed the earlier messages."

        foreground = {"role": "user", "content": "Continue with the orchard. " * (5400 if mode == "oversized-input" else 1800)}
        if mode == "internal-restart":
            foreground["provenance"] = {
                "kind": "internal_system",
                "sourceTool": "main_session_restart_recovery",
            }
        checkpoints = []
        checkpoint_modes = {"flush-first", "direct", "cancel-before-write", "cancel-after-write",
                            "summary-failure", "suppressed-guarded-write"}

        async def flush(turn):
            checkpoints.append(turn.flush_request.target)
            if mode in {"cancel-after-write", "summary-failure", "suppressed-guarded-write"}:
                args = {"path": turn.flush_request.target, "content": "Birch uses port 8421.\n"}
                turn.record_message({"role": "assistant", "content": [
                    {"type": "toolCall", "name": "write", "id": "save", "arguments": args},
                ]})
                assert (await turn.dispatch_async("save", "write", args))["status"] == "ok"
            if mode.startswith("cancel-"):
                operation.cancel()
                await asyncio.wait_for(turn.cancel_requested.wait(), 5)
            turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "NO_REPLY"}]})

        operation = asyncio.create_task(runner.run_turn(
            foreground,
            execute=ProviderTurnExecutor(model, 16_000, provider, summarize, keep_recent_tokens=512),
            execute_flush=flush if mode in checkpoint_modes else None,
            request_id="new-foreground",
            prompt_context=None if mode == "direct" else RuntimePromptInput(
                history_replay=HistoryReplayContext(model), suppress_next_user_message_persistence=suppressed,
            ),
        ))
        if mode.startswith("cancel-"):
            with pytest.raises(asyncio.CancelledError):
                await operation
            assert len(checkpoints) == 1 and not summaries and not requests
            assert runner.last_outcome.cancelled and not runner.last_outcome.transcript_committed
            assert runner.last_outcome.memory_writes_committed == (mode == "cancel-after-write")
            assert (workspace / checkpoints[0]).read_bytes() == (
                b"Birch uses port 8421.\n" if mode == "cancel-after-write" else b""
            )
            reopened = MemorySessionCatalog(db).read_continuation(sid, session_key=key)
            assert not any(e.get("type") == "compaction" or e.get("id") == "new-foreground:user"
                           for e in reopened["events"])
            assert any(e.get("id") == "external-user" for e in reopened["visibleEvents"])
            assert reopened["instanceEntry"].get("compactionCount", 0) == 0
            assert not reopened["instanceEntry"].get("memoryFlush")
            assert not reopened["instanceEntry"].get("sdkHostLifecycle", {}).get("pendingMemoryPublication")
            return
        outcome = await operation
        if mode == "summary-failure":
            assert len(checkpoints) == len(summaries) == 1 and not requests
            assert (workspace / checkpoints[0]).read_bytes() == b"Birch uses port 8421.\n"
            saved = MemorySessionCatalog(db).read_continuation(sid, session_key=key)
            assert saved["instanceEntry"]["memoryFlush"]["kind"] == "succeeded"
            assert not any(e.get("type") == "compaction" or e.get("id") == "new-foreground:user"
                           for e in saved["events"])
            assert runner.last_outcome is outcome
            assert [failure.phase for failure in outcome.failures] == ["precheck"]
            assert not outcome.transcript_committed and not outcome.appends
            assert outcome.memory_writes_committed and outcome.memory_publication == "committed"
            assert outcome.flush.wrote
            [receipt] = outcome.tools
            assert receipt["maintenance"] and receipt["toolCallId"] == "save"
            return
        if mode == "oversized-input":
            assert not summaries and not requests
            assert len(outcome.failures) == 1 and "on its own" in outcome.failures[0].message
            saved = catalog.read_continuation(sid, session_key=key)
            assert any(e.get("id") == "external-user" for e in saved["visibleEvents"])
            assert not any(e.get("type") == "compaction" or e.get("id") == "new-foreground:user" for e in saved["events"])
            return
        if mode in {"flush-first", "direct"}:
            assert len(checkpoints) == 1
        if mode == "suppressed-guarded-write":
            assert len(checkpoints) == 1 and outcome.memory_writes_committed
            assert (workspace / checkpoints[0]).read_bytes() == b"Birch uses port 8421.\n"
        if mode == "suppressed-guarded-conflict":
            assert not requests and "state changed before runtime admission" in outcome.failures[0].message
            assert catalog.get_session_entry(key)["sdkHostLifecycle"]["lastTurnId"] == "independent-owner"
            return
        assert summaries
        physical = list(catalog.read_transcript(sid).events)
        visible = catalog.read_continuation(sid, session_key=key)["visibleEvents"]
        assert any(e.get("id") == "external-user" for e in physical)
        if concurrent:
            assert catalog.get_session_entry(key).get("compactionCount", 0) == 0
            assert not requests and len(outcome.failures) == 1
            if suppressed:
                assert "transcript changed" in outcome.failures[0].message
            else:
                assert outcome.failures[0].error_type == "SqliteTranscriptMutationConflictError"
            assert any(e.get("id") == "concurrent" for e in visible)
            assert not any(
                e.get("type") == "compaction" or e.get("id") == "new-foreground:user" for e in physical
            )
            return
        assert not outcome.failures and len(requests) == 1
        assert sum(e.get("type") == "compaction" for e in physical) == 1
        assert catalog.get_session_entry(key)["compactionCount"] == 1
        assert outcome.session.entry["compactionCount"] == 1
        assert sum(e.get("customType") == "test-queued-metadata" for e in visible) == 1
        assert any(e.get("id") == "external-user" for e in visible) == (suppressed or mode in {"internal-restart", "direct"})
        [current] = [e for e in visible if e.get("id") == "new-foreground:user"]
        if suppressed:
            assert current["customType"] == "host-turn-admission"
            assert "Continue with the orchard." not in str(physical)
            assert "Continue with the orchard." in str(requests[0])
            retry = await runner.run_turn(
                foreground, request_id="new-foreground",
                execute=ProviderTurnExecutor(model, 16_000, provider, summarize, keep_recent_tokens=512),
                prompt_context=RuntimePromptInput(suppress_next_user_message_persistence=True),
            )
            assert "already admitted" in retry.failures[0].message and len(requests) == 1
        else:
            assert "Continue with the orchard." in current["message"]["content"]
            assert ("Queued orchard note" in current["message"]["content"]) == (mode != "direct")

    asyncio.run(exercise())
