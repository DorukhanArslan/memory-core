# Configure memory

With default settings, the SDK uses the embedding provider supplied by the host. Without one, it uses keyword search. Set `vector_search=False` to select keyword indexing explicitly.

```python
from pathlib import Path

from memory_remains import FeatureFlags, Memory, MemoryConfig

config = MemoryConfig(workspace_dir=Path("."), flags=FeatureFlags(vector_search=False))
memory = Memory.from_workspace(".", config=config)
```

### Hybrid search

Supply an embedding provider to combine keyword and vector scores.

```python
import os
from pathlib import Path

from memory_remains import HostKit, OpenAICompatibleEmbeddingProvider

kit = HostKit.open(
    Path("agent-memory"),
    embedding_provider=OpenAICompatibleEmbeddingProvider(
        api_key=os.environ["OPENAI_API_KEY"],
        model="text-embedding-3-small",
    ),
)
```

Set `base_url` on the provider to use another compatible endpoint. With explicit `FeatureFlags(vector_search=True)`, opening the workspace requires a provider. If an existing vector index loses its provider in automatic mode, the SDK can search its published words when the workspace, agent and source hashes still match. Refreshing that index requires the provider. Reopen with the provider to resume vector search.

| FeatureFlags field | Default | Effect when enabled |
| --- | --- | --- |
| `memory` | True | The host can offer the search tool. |
| `vector_search` | True | Use embeddings for retrieval. |
| `text_search` | True | Use the SQLite full-text index. |
| `mmr` | True | Favor diversity when ranking hybrid results. |
| `temporal_decay` | True | Apply age-based scoring to dated notes. |
| `curated_memory_writes` | True | Offer the write operations permitted by the host policy. |
| `subject_promotion` | False | Enable manual subject consolidation. For [automatic phases](usage.md#consolidate-notes), pass `dreaming=True` when you open a subject. |

Keep at least one search mode enabled. An explicit `FeatureFlags` object takes precedence over the scoring switches in `MemoryConfig`.
