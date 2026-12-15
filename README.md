# memory-core

Give a Python agent persistent Markdown notes and search them with SQLite. Each hit points to its source lines. Your application owns the model and the conversation.

## Install

Use Python 3.11 or later. Install `memory-remains` from PyPI and import `memory_core` in Python.

```sh
python -m pip install memory-remains==0.2.0
```

## Quickstart

Run this example in a new directory. It uses local keyword search and requires no API key.

```python
from datetime import datetime, timezone
from pathlib import Path

from memory_core import FeatureFlags, Memory, MemoryConfig

root = Path("agent-memory")
config = MemoryConfig(
    workspace_dir=root,
    flags=FeatureFlags(vector_search=False),
)

# Save a note and index it.
memory = Memory.from_workspace(root, config=config)
path = f"memory/{datetime.now(timezone.utc):%Y-%m-%d}.md"
memory.workspace.append_daily_memory(
    path, "- I prefer technical answers in English."
)
memory.store.reindex(memory.workspace)

# Reopen the same workspace, as you would in another session.
reopened = Memory.from_workspace(root, config=config)
result = reopened.search("technical answers")
print(result["results"][0]["snippet"])
```

The output includes the saved preference and its Markdown line range. The same search works after you restart Python. The [portable example](https://github.com/DorukhanArslan/memory-core/blob/main/examples/portable_memory.py) also updates and deletes the note.

## Guides

| To | Read |
| --- | --- |
| Store notes and read a cited passage | [Use memory](https://github.com/DorukhanArslan/memory-core/blob/main/docs/usage.md) |
| Connect an agent or a LangGraph application | [Agent integration](https://github.com/DorukhanArslan/memory-core/blob/main/docs/host_kit.md) |
| Select keyword or hybrid search | [Configuration](https://github.com/DorukhanArslan/memory-core/blob/main/docs/feature_flags.md) |
| Run the console, tests, or package checks | [Development](https://github.com/DorukhanArslan/memory-core/blob/main/docs/release.md) |
| Check compatibility with OpenClaw v2026.12.4 | [Measured behavior](https://github.com/DorukhanArslan/memory-core/blob/main/docs/openclaw-2026-12-4.md) |

## License

Original SDK code uses the MIT license. The distribution includes notices for the OpenClaw port, Unicode data and V8 math functions. [MIT](https://github.com/DorukhanArslan/memory-core/blob/main/LICENSE) · [OpenClaw](https://github.com/DorukhanArslan/memory-core/blob/main/LICENSE.openclaw) · [Unicode](https://github.com/DorukhanArslan/memory-core/blob/main/LICENSE.unicode) · [V8 and fdlibm](https://github.com/DorukhanArslan/memory-core/blob/main/LICENSE.v8)
