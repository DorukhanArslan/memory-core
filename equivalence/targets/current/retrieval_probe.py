"""Search the same persisted notes with fixed embeddings before and after reopen."""

from datetime import datetime
import json
from pathlib import Path
import sys
from unittest.mock import patch

from memory_remains import FeatureFlags, Memory, MemoryConfig


def measure(directory, fixture):
    root = directory / "retrieval-workspace"
    documents = {row["text"]: row["vector"] for row in fixture["documents"]}
    queries = {row["text"]: row["vector"] for row in fixture["queries"].values()}
    for row in fixture["documents"]:
        path = root / row["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(row["text"], encoding="utf-8")

    class FixedEmbeddings:
        provider_id = "mock"
        model = "retrieval-fixture"

        def __init__(self):
            self.indexed = set()
            self.queried = set()

        def embed_documents(self, texts):
            self.indexed.update(text.strip() for text in texts)
            return [documents[text.strip()] for text in texts]

        def embed_query(self, text):
            self.queried.add(text)
            return queries[text]

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(fixture["nowMs"] / 1000, tz=tz)

    observations = {}
    with patch("memory_remains.index.temporal_decay.datetime", FixedClock):
        for mode in ("vector", "hybrid"):
            config = MemoryConfig(root, store_path=directory / f"{mode}.sqlite", citation_mode="on",
                                  flags=FeatureFlags(text_search=mode == "hybrid"))
            for reopen in (False, True):
                provider = FixedEmbeddings()
                memory = Memory.from_workspace(root, embedding_provider=provider, config=config,
                                               initialize=False, reindex=not reopen)
                samples = {}
                for name, query in fixture["queries"].items():
                    result = memory.search(query["text"], max_results=query["maxResults"],
                                           min_score=query["minScore"], corpus="memory")
                    samples[name] = [{key: row[key] for key in
                                      ("path", "startLine", "endLine", "snippet", "score", "citation", "source")}
                                     for row in result["results"]]
                if provider.indexed != (set() if reopen else set(documents)):
                    raise ValueError("Unexpected document embedding calls")
                if provider.queried != set(queries):
                    raise ValueError("Missing query embedding calls")
                if reopen:
                    observations[mode + "Reopen"] = samples
                else:
                    observations.update({mode + name: hits for name, hits in samples.items()})
    return observations


if __name__ == "__main__":
    directory, fixture_file = map(Path, sys.argv[1:])
    rows = measure(directory, json.loads(fixture_file.read_bytes()))
    (directory / "retrieval-results.json").write_text(json.dumps(rows), encoding="utf-8")
