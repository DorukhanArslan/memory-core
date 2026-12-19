# Connect an agent

Your application supplies the model, authenticates the sender and controls tool permissions. Use a separate workspace for each user. A workspace holds shared notes. A session identifies one conversation.

## Persist a conversation

Run the [two-turn example](../examples/host_session_lifecycle.py) from the checkout. A scripted model saves a preference, a decision and an event in one turn. It finds the decision on the next turn and reopens the transcript. No API key is required.

```sh
uv run --frozen python examples/host_session_lifecycle.py
```

Check `firstTurn.files` for the three paths and `immediateFollowup.actualHits` for the citation. Line numbers depend on the existing file content.

To connect your model, replace the scripted callbacks.

1. Open a `MemorySessionCatalog` from `memory_remains.session_catalog` in a separate SQLite file in the workspace. Pass it and a `SessionState` to `HostSessionRunner.open()`. Reuse the authorized session key and ID after a restart.
2. Call `outcome = await runner.run_turn(text, execute=callback, execute_flush=flush, sender_is_owner=is_owner)`. Determine ownership from the authenticated sender. Use the same `request_id` for retries of one request.
3. In the callback, send `turn.model_request()` to your provider through its adapter. Record each assistant message, including tool calls, with `turn.record_message()`. For each call, use `await turn.dispatch_async(call_id, name, arguments)`. Send the updated request back to the model until it replies.
4. Return a `HostModelResult` with token usage. Check `outcome.ready` and `outcome.failures` after the turn.

The short example omits maintenance. A due flush needs a separate `execute_flush` callback. Use its `turn.messages` to save durable facts to a daily note before compaction. Keep the maintenance reply out of the chat.

To resume interrupted work, check the caller's current permission to run the agent. Send the restart event to the original session with a stable request ID. A removed or replaced session cannot receive the event.

For incognito chats, use the in-memory session catalog directly. `HostSessionRunner` rejects incognito session keys.

Use [`ManagedHostSession`](../memory_remains/host/managed_session.py) to manage the catalog and index together. Searches read the last published index. New session messages normally appear after 30 seconds without writes or active turns. A five-minute background check finds missed updates.

## Manage your own conversation history

If your application already stores history, replace `call_my_llm` in the [HostKit example](../examples/quickstart.py) with your provider call.

| Stage | SDK call | Host action |
| --- | --- | --- |
| Open | `HostKit.open()` | Select the workspace and search mode. |
| Prepare | `kit.before_turn(state)` | Send the system prompt, user input and tool definitions to the model. |
| Execute | `kit.dispatcher(turn.session)` | Send each tool result back to the model. |
| Complete | `kit.after_turn()` | Deliver the reply. Supply the transcript, usage and actual model context limit. |
| Flush | `record.flush` | Run the requested maintenance turn. Pass its result or error to `complete()`. |
| Reset | `kit.on_new_session()` | Save the returned session state. An incognito reset returns `saved=None` and writes no session note. |

See the [LangGraph guide](integrations/langgraph.md) or the [streaming example](../examples/live_streaming.py) for other model loops.

## Workspace context

Send the system prompt that the SDK prepares for each turn. It selects files by session type and applies size limits. A direct chat can use `AGENTS.md` for instructions, `SOUL.md` for tone, `IDENTITY.md` for the agent's identity, `USER.md` for preferences and `MEMORY.md` for decisions. Use `memory_search` to find [daily notes](usage.md#choose-where-to-write) and other details on demand.

## Project memory

Pass trusted project IDs in `active_project_keys` when you open the kit. A tagged entry in `MEMORY.md` or `USER.md` reaches the prompt only when all its keys are active. Untagged entries remain visible.

On an owner's direct turn, the kit also reads trusted, indexed project facts from `MEMORY.md` and includes source lines in the request. If the index is unavailable or the read takes more than one second, the kit omits this section. For another sender, use `sender_is_owner=False` with the runner or `allow_project_recall=False` with `kit.before_turn()`.

## Reminders and scheduled jobs

**Message triggers.** Pass an authenticated `IntentAudience` from `memory_remains.standing_intents` to `HostSessionRunner.run_turn()`. People who share an agent can use `intent` to list and cancel all its reminders. Only the creator's messages trigger a new reminder by default. The runner adds each eligible reminder to the current request once.

With `HostKit`, pass the same audience to `before_turn()` and `dispatcher()`. Supply `user_text` and prepend `turn.prepend_context` to the current user message.

**External timers.** If your application already has a scheduler, use `kit.run_heartbeat_task()` to reserve a heartbeat task and record its outcome.

**Session jobs.** Reserve the due slot with `FileAutomationStore.claim_session_job()` from `memory_remains.automation`. Pass the terminal text, recorded result and turn status to `resolve_automation_reply()` in `memory_remains.automation_reply`. Check `skip_delivery` before sending. Call `store.complete_session_job()` with the claim, reply and confirmed delivery outcome.

## Run heartbeat checks

The current checkout includes an optional Python timer. PyPI 0.2.0 requires an external timer. For a [local demo](../examples/heartbeat_scheduler.py), run `uv run --frozen python examples/heartbeat_scheduler.py`. It waits for a file, stays quiet on the first check and prints an alert on the next one. It needs no API key.

This SDK feature runs only explicit heartbeat tasks. [OpenClaw v2026.12.4](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/docs/gateway/heartbeat.md#upgrade-an-existing-monitor) converts these tasks to ordinary `agentTurn` jobs. Its Gateway waits for an idle session and defers checks missed during downtime. Your application still handles those migrated jobs.

Use one scheduler per agent and workspace. Choose a session and channel authorized for **all** of that agent's heartbeat tasks. Supply your own `check`, `notify` and `run_application` functions.

```python
from memory_remains import HostKit, SessionState

kit = HostKit.open("agent-memory")
session = SessionState.new(
    session_key="agent:main:heartbeat", session_id="checks", kind="heartbeat"
)
checks = kit.heartbeat_scheduler(session, reply=check, send=notify)
checks.schedule("calendar", "Check for a meeting in the next hour.", every="30m")
with checks:
    run_application()
```

- Supply synchronous functions. `check(run)` receives a `HeartbeatRun`. Read `run.turn.message` and return alert text or `"NO_REPLY"`. The SDK calls `notify(text)` for a new alert. Raise an exception if delivery fails. The worker records the failure and delays the retry.
- The first check runs after one interval. The default is 30 minutes. The scheduler uses the default `FileAutomationStore`. On restart, the worker runs an overdue task once. Repeating the same declaration preserves the next run time.
- Use `checks.cancel("calendar")` to remove a task before changing its interval or prompt. A running check can finish. Other session jobs stay with your application.
- For application lifecycle hooks, call `checks.start()` and `checks.close()`. Closing waits for the active check and keeps the schedules. Set timeouts on external calls. After a crash, check any task marked as running before you reschedule it.
- The SDK suppresses a repeat of the last alert sent in the same session for 24 hours. Save `checks.session.to_json()` and restore it with `SessionState.from_json()` to keep that history across restarts. OpenClaw's migrated jobs can send repeated alerts.
