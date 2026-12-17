# Use memory

Give each authenticated user a separate workspace. All sessions that use the same directory share its Markdown files.

The default search index for a new workspace is `.memory-remains/main.sqlite`. If the workspace already has a `.memory-core` directory, the SDK continues to use it in place. Keep the entire directory when you move a workspace. It also contains reminder state and deletion records. If both directory names exist, the SDK stops to avoid combining unrelated state. Back up both directories and identify the correct one before reopening the workspace.

## Choose where to write

Open the workspace with `memory = Memory.from_workspace(root)`. Your app or model chooses where each part of a message belongs. One turn can write to all three files. Call these methods on `memory.curator()` or let the model use the tools your policy permits.

| What the user says | File | Method |
| --- | --- | --- |
| "Always answer in English." | `USER.md` | `upsert_user_directive()` |
| "The Atlas API uses port 8421." | `MEMORY.md` | `add_memory_entry()` |
| "We moved staging to Dublin today." | `memory/YYYY-MM-DD.md` | `append_daily_note()` |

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

To promote recurring facts into `MEMORY.md`, use [`memory_remains.consolidation`](../memory_remains/consolidation/__init__.py). The host records search hits with `record_short_term_recalls()` and schedules `run_dreaming_sweep()`. The light and REM phases collect signals. The deep phase selects eligible entries by score, recall count and query diversity. You can also set an age limit or supply a model for consolidation.
