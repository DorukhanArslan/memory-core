<h1 align="center">
  <a href="https://github.com/DorukhanArslan/memory-remains#gh-dark-mode-only"><picture>
    <source srcset="docs/banner-dark.svg">
    <img alt="memory-remains — Local agent memory" src="https://raw.githubusercontent.com/DorukhanArslan/memory-remains/main/docs/banner-dark.svg">
  </picture></a>
  <a href="https://github.com/DorukhanArslan/memory-remains#gh-light-mode-only" aria-label="memory-remains — Local agent memory"><picture>
    <source srcset="docs/banner.svg">
    <img alt="">
  </picture></a>
</h1>

<p align="center">
  <em>Models&nbsp;come&nbsp;and&nbsp;go. <strong>The&nbsp;memory&nbsp;remains.</strong></em>
</p>

<p align="center">
  <a href="https://github.com/DorukhanArslan/memory-remains/actions/workflows/offline.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/DorukhanArslan/memory-remains/offline.yml?branch=main&amp;label=CI&amp;style=flat-square"></a>
  <a href="https://pypi.org/project/memory-remains/"><img alt="PyPI version" src="https://img.shields.io/pypi/v/memory-remains?label=PyPI&amp;style=flat-square&amp;color=147D81"></a>
  <a href="https://www.python.org/downloads/"><img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square"></a>
  <a href="https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE"><img alt="Original SDK code, MIT license" src="https://img.shields.io/badge/SDK%20code-MIT-17834C?style=flat-square"></a>
</p>

An unofficial Python port of [OpenClaw’s memory system](https://github.com/openclaw/openclaw). Store notes in Markdown and search them with SQLite.

> **You** · I keep mornings free for focused work.<br>
> **You, next session** · Should I suggest a morning or afternoon call?<br>
> **Agent** · Afternoon. You keep mornings free for focused work. `MEMORY.md#L7-L10`

**[Demo](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/host_session_lifecycle.py)** · [LangGraph](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/integrations/langgraph.md) · [Streaming](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/live_streaming.py) · [FastAPI](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/release.md#run-the-console) · [Docs](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/README.md)

## Quickstart

Use Python 3.11 or later. From the repository root, install the current SDK.

```sh
python -m pip install .
```

The current SDK supports both `memory_remains` and `memory_core`. For the published **0.2.0** release, run `python -m pip install memory-remains==0.2.0` and use `from memory_core import Memory` in the example.

Run this in a new directory. The example uses local keyword search and needs no API key.

```python
from memory_remains import Memory

root = "agent-memory"
memory = Memory.from_workspace(root)
notes = memory.curator()

# USER.md — a standing instruction
notes.upsert_user_directive("Keep replies short.")

# MEMORY.md — a routine
notes.add_memory_entry("Schedule", "I keep mornings free for focused work.")

# memory/YYYY-MM-DD.md — today's event
notes.append_daily_note("Finished the first draft.")

reopened = Memory.from_workspace(root)
result = reopened.search("mornings")
print(result["results"][0]["snippet"])
```

Each write updates the index. Search for `"draft"` or `"replies"` to find the other notes. Use `reopened.get()` to read the [cited lines](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/usage.md#read-a-citation).

## Integrate a chat agent

1. **Isolate users.** Give each authenticated user a separate workspace. All sessions in it share notes.
2. **Keep history.** Use [`HostSessionRunner`](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/host_kit.md#persist-a-conversation) with a persistent `MemorySessionCatalog`. If your app stores its own transcript, use [`HostKit`](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/quickstart.py).
3. **Connect your model.** Send it the SDK prompt and permitted tools. Dispatch `memory_search` for recall, `memory_get` for Markdown and [write tools](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/usage.md#choose-where-to-write) for changes. Send results back to the model.
4. **Verify persistence.** Run the [two-user example](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/portable_memory.py). It tests citations, edits, deletion and isolation across process restarts.

## Features

| Feature | What it does |
| --- | --- |
| [Workspace context](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/host_kit.md#workspace-context) | Build the prompt from agent instructions, identity, user preferences and long-term memory. |
| [Hybrid search](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/feature_flags.md#hybrid-search) | Combine keywords and embeddings. Rank results by recency and diversity. |
| [Project recall](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/host_kit.md#project-memory) | Add cited facts from active projects before a direct reply to the owner. |
| [Session recovery](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/host_kit.md#persist-a-conversation) | Reopen history and resume interrupted work. Use `ManagedHostSession` for background transcript indexing. |
| [Flush and compaction](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/openclaw-2026-12-4.md#flush-and-heartbeat) | Supply `execute_flush` to save facts before shortening history. Replay completed tool calls without executing them again. |
| [Consolidation](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/usage.md#consolidate-notes) | Set `dreaming=True` in the current checkout to run Light, REM and Deep automatically after daily writes and recalls. |
| [Reminders](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/host_kit.md#reminders-and-scheduled-jobs) | Trigger reminders when a message matches a saved condition. |
| [Heartbeat scheduler](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/host_kit.md#run-heartbeat-checks) | Wait for the agent to finish a conversation before running a check. Keep pending checks across restarts. [Try it locally](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/heartbeat_scheduler.py) with the current checkout. |
| [Privacy](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/openclaw-2026-12-4.md#release-boundaries) | Restrict transcript access, use the in-memory catalog for incognito sessions and mask registered secrets during replay. |

## Why a Python port?

[OpenClaw](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/docs/concepts/memory.md#how-it-works) keeps long-term memory in the workspace. The agent searches the same Markdown files you can read, edit and version. You can switch models or rebuild the search index without migrating your notes.

This port lets a Python agent use that memory layer on its own. Your application keeps its model, tool loop and session store. In our integration with OpenClaw, searching for a note and reading the cited lines took two round trips to a Node.js worker. Here, both are local Python calls.

[Compare startup, indexing and retrieval on 1,000 notes](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/openclaw-2026-12-4.md#local-search-latency)

## Compatibility and license

[OpenClaw v2026.12.4](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/openclaw-2026-12-4.md) is our starting point. Future releases will diverge where Python apps have different needs. We’ll keep testing against this baseline and document those differences.

Version 0.2.0 passed [91 checks](https://github.com/DorukhanArslan/memory-remains/actions/runs/49576119438). The SDK matched 50 of 54 baseline outputs. In the other four, it masked registered secrets.

Thanks to Peter Steinberger and the [OpenClaw contributors](https://github.com/openclaw/openclaw/graphs/contributors) for the original implementation.

Original SDK code uses the [MIT license](https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE). See the notices for [OpenClaw](https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE.openclaw), [Unicode](https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE.unicode) and [V8 and fdlibm](https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE.v8).
