# Connect an agent

Use `HostKit` when your application already calls a model. The host authenticates users, owns the conversation, and persists the session state.

| Stage | SDK call | Host action |
| --- | --- | --- |
| Open | `HostKit.open()` | Select the workspace and search mode. |
| Prepare | `kit.before_turn(state)` | Send the system prompt, user input, and tool definitions to the model. |
| Execute | `kit.dispatcher(turn.session)` | Send each tool result back to the model. |
| Complete | `kit.after_turn()` | Deliver the reply. Supply the transcript, usage, and actual model context limit. |
| Flush | `record.flush` | Run the requested maintenance turn. Pass its result or error to `complete()`. |
| Reset | `kit.on_new_session()` | Save the returned session state. An incognito reset returns `saved=None` and writes no session note. |

Replace `call_my_llm` in the [host loop](../examples/quickstart.py) with your provider call. To try a local session with a scripted provider, run `python examples/host_session_lifecycle.py` from the checkout.

For event-conditioned reminders, pass an authenticated `IntentAudience` from `memory_core.standing_intents` to `HostSessionRunner.run_turn()`. People who share an agent can use `intent` to list and cancel its reminders. A new reminder fires for its creator by default. The runner puts matching reminders in the current model request once per eligible firing. A direct `HostKit` host passes the same audience to `before_turn()` and `dispatcher()`, supplies `user_text` and prepends `turn.prepend_context` to this request's user message.

Use `HostSessionRunner` with a persistent `MemorySessionCatalog` to reopen a transcript. Use `ManagedHostSession` when the SDK should manage the catalog and index together. Record sender identity and tool permissions from trusted host data. To resume interrupted work, check the caller’s current run permission and reopen the original session key and ID. Pass the restart event to `run_turn` with a stable request ID. A removed or replaced session cannot receive the event.

Managed search reads the last published index. New session messages normally appear after 30 seconds without writes or active turns. A five-minute background check also finds missed updates.

For a scheduled session job, reserve its due slot with `FileAutomationStore.claim_session_job()`. Pass the terminal text, recorded result and turn status to `resolve_automation_reply()` in `memory_core.automation_reply`. Check `skip_delivery` before sending. Call `store.complete_session_job()` with the claim, reply and confirmed delivery outcome.

Pass trusted project IDs in `active_project_keys` when you open the kit. A tagged entry in `MEMORY.md` or `USER.md` reaches the prompt only when all its keys are active. Untagged entries remain visible. On an owner’s direct turn, the kit also reads trusted, indexed project facts from `MEMORY.md`. The model receives their source lines. An unavailable index or a read over one second leaves this section empty. Set `allow_project_recall=False` when preparing a turn for another person.

For graph-based applications, use the [LangGraph guide](integrations/langgraph.md). For streaming applications, the [live example](../examples/live_streaming.py) shows where the host supplies partial output and records durable facts.
