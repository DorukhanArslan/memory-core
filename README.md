# memory-core

Give a Python agent persistent notes and search results with source lines.
The SDK stores notes as Markdown and indexes them in SQLite. Your application owns the model and the conversation.

## Install

Use Python 3.11 or later. From a checkout, run:

```sh
python -m pip install .
```

The package has no index release yet.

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

The output contains the preference and its source. The date in the file name is the day the example ran.

```text
- I prefer technical answers in English.

Source: memory/2026-12-07.md#L1-L2
```

You can close Python between saving and searching. The next process reads the same workspace.
For a complete example that also updates and deletes a preference, run this command from the checkout:

```sh
python examples/portable_memory.py
```

## Guides

| To | Read |
| --- | --- |
| Store notes and read a cited passage | [Use memory](docs/usage.md) |
| Connect an agent or a LangGraph application | [Agent integration](docs/host_kit.md) |
| Select keyword or hybrid search | [Configuration](docs/feature_flags.md) |
| Run the console, tests, or package checks | [Development](docs/release.md) |
| Check compatibility with OpenClaw v2026.12.4 | [Measured behavior](docs/openclaw-2026-12-4.md) |

## License notices

The port includes code from OpenClaw. The package includes the [upstream MIT notice](LICENSE.openclaw)
and the [Unicode notice](LICENSE.unicode). The [exponential function](memory_core/index/_js_exp.py)
contains additional license notices. The project's own license declaration remains open.
