# memory-core

Give a Python agent persistent Markdown notes and search them with SQLite. Each hit points to its source lines. Your application owns the model and the conversation.

## Install

Use Python 3.11 or later. Install from a source checkout.

```sh
python -m pip install .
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

The output includes the saved preference and its Markdown line range. The same search works after you restart Python. For an example that also updates and deletes the note, run `python examples/portable_memory.py`.

## Guides

| To | Read |
| --- | --- |
| Store notes and read a cited passage | [Use memory](docs/usage.md) |
| Connect an agent or a LangGraph application | [Agent integration](docs/host_kit.md) |
| Select keyword or hybrid search | [Configuration](docs/feature_flags.md) |
| Run the console, tests, or package checks | [Development](docs/release.md) |
| Check compatibility with OpenClaw v2026.12.4 | [Measured behavior](docs/openclaw-2026-12-4.md) |

## License

Original SDK code uses the MIT license. The distribution includes notices for the OpenClaw port, Unicode data and V8 math functions. [MIT](LICENSE) · [OpenClaw](LICENSE.openclaw) · [Unicode](LICENSE.unicode) · [V8 and fdlibm](LICENSE.v8)
