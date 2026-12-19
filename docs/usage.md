# Use memory

Give each authenticated user a separate workspace. All sessions that use the same directory share its Markdown files.

The default search index for a new workspace is `.memory-remains/main.sqlite`. If the workspace already has a `.memory-core` directory, the SDK continues to use it in place. Keep the entire directory when you move a workspace. It also contains reminder state and deletion records. If both directory names exist, the SDK stops to avoid combining unrelated state. Back up both directories and identify the correct one before reopening the workspace.

## Choose where to write

Open the workspace with `memory = Memory.from_workspace(root)`. Your app or model chooses where each part of a message belongs. One turn can write to all three files. Call these methods on `memory.curator()` or let the model use the tools your policy permits.

| What the user says | File | Method |
| --- | --- | --- |
| "Keep replies short." | `USER.md` | `upsert_user_directive()` |
| "I keep mornings free for focused work." | `MEMORY.md` | `add_memory_entry()` |
| "Finished the first draft." | `memory/YYYY-MM-DD.md` | `append_daily_note()` |

To change a directive, pass the old text in `supersede`. To correct or delete a fact in `MEMORY.md`, call `replace_memory_entry()` or `remove_memory_entry()` with the old entry. The [two-user example](../examples/portable_memory.py) checks both operations across restarts.

The curator updates the index after each of these writes. If the result has an `after_write_error`, the file has already changed. Fix the error and run `memory.store.reindex(memory.workspace)` without repeating the write. Also refresh the index after a manual edit. Opening the workspace does this by default.

With `EXTENDED_WORKSPACE_LAYOUT` from `memory_remains.bootstrap.layout`, you can also call `memory.curator(layout=EXTENDED_WORKSPACE_LAYOUT).set_proactive_preferences(text)`. This replaces `PROACTIVE_PREFERENCES.md` without adding it to search.

## Read a citation

Continue the [quickstart](../README.md#quickstart). A search hit gives you a snippet and an inclusive line range. Read the original Markdown before you quote it.

```python
for hit in result["results"]:
    start = hit["startLine"]
    source = reopened.get(
        hit["path"], from_line=start, lines=hit["endLine"] - start + 1
    )
    if source["status"] == "ok":
        print(hit["citation"], source["text"])
```

For vector search, see [hybrid search](feature_flags.md#hybrid-search).

## Consolidate notes

Set `dreaming=True` when opening memory. The option is off by default and requires the current checkout. This example uses a demo account ID. In a chatbot, take the ID from your authenticated session.

```python
from memory_remains.live import LiveTurnContext, SubjectMemory

with SubjectMemory.open(
    workspace_dir="chat-data", subject_id="customer-42", dreaming=True,
) as user:
    user.memory.curator().append_daily_note("I prefer afternoon appointments.")
    turn = user.prepare_live_turn(
        LiveTurnContext(user.subject_id, "chat-2", "When do I prefer appointments?")
    )
    print(turn.memory_context)
```

Reuse the handle across turns. An eligible hit on a dated note, a new curated daily note or a saved session summary starts a 30-second batch. The SDK records the hit once, including during streaming. Further activity on that handle joins the batch without restarting the timer. A shared background thread runs the phases in order.

1. **Light** groups recent evidence from daily notes and recalls.
2. **REM** looks for recurring themes and potential lasting facts.
3. **Deep** promotes qualifying entries to `MEMORY.md` and updates the index. One successful search may fall below the score, frequency or diversity thresholds.

Reports with evidence appear under the user's `memory/dreaming/` directory. Pass `on_event=callback` to observe `memory.dream.completed` events and their `phase` and `outcome`. The callback can run on a background thread. Other events may contain user queries.

The same option works with `Memory.from_workspace()`, `HostKit.open()` and `HostSessionRunner.open()`. Use `close()` on the memory handle or kit at shutdown (`runner.kit.close()` for a runner). Exiting a `with` block also finishes pending work immediately. The queue lives in the process. A forced exit can drop a pending batch. Stored notes remain available for the next cycle.

Dreaming uses saved evidence without calling a chat model. Your app still decides which messages to save and supplies a model if it calls `record_session_summary()`. To control the schedule yourself, leave automatic dreaming off and use [`memory_remains.consolidation`](../memory_remains/consolidation/__init__.py). The existing `HostKit` option `dreaming_enabled=True` only records tool recalls.
