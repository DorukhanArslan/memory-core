# Use memory

Use a separate workspace for each user. Map the authenticated user to a directory in the host application.

```mermaid
flowchart LR
    A[Write a Markdown note] --> B[Update the SQLite index]
    B --> C[Search for a phrase]
    C --> D[Read the cited source lines]
```

| Location | Contents |
| --- | --- |
| `MEMORY.md` | Long-term notes |
| `USER.md` | Preferences and standing instructions |
| `memory/YYYY-MM-DD.md` | Daily notes |
| `.memory-core/main.sqlite` | Default local search index for the main agent |

1. Open the workspace with `Memory.from_workspace()`. Use the [local configuration](feature_flags.md) for keyword search.
2. Write a daily note with `memory.workspace.append_daily_memory(path, text)`. For curated entries, use `memory.curator()` to add, replace, or remove an entry.
3. After you edit a file directly, call `memory.store.reindex(memory.workspace)`. Opening the workspace also refreshes the index by default.
4. Call `memory.search(query)`. Each hit contains a path, a line range, a citation, and a snippet.
5. Call `memory.get(path, from_line=start, lines=count)` to read that range. Check the returned status before using the text.

For a working sequence across separate processes, see the [two-user example](../examples/portable_memory.py).
