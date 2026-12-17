"""Measure search visibility across an overlapping forget and full refresh."""

import json
from pathlib import Path
import subprocess
import sys

from memory_remains import Memory, MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger, MemoryIndexRevisionConflictError


def measure(phase, directory, fixture_file):
    fixture = json.loads(fixture_file.read_bytes())
    root = directory / "workspace"
    config = MemoryConfig(root, store_path=directory / "index.sqlite")
    ledger = MemoryEntryOriginLedger(lambda _: config.resolved_store_path())
    target = root / fixture["target"]["path"]
    rows = {}

    def vector(text):
        return [float(fixture[key]["query"] in text) for key in ("target", "control")]

    class Embeddings:
        provider_id = "mock"
        model = "refresh-fixture"

        def embed_query(self, text):
            return vector(text)

        def embed_documents(self, texts):
            if phase == "refresh" and any(fixture["edit"].strip() in text and fixture["target"]["query"] in text
                                          for text in texts):
                if "forgetDuringRefresh" in rows:
                    raise AssertionError("The stale input was embedded twice")
                # A separate process commits the forget before this stale batch returns.
                subprocess.run([sys.executable, "-m", __spec__.name, "forget", directory, fixture_file],
                               check=True, timeout=60)
                rows["forgetDuringRefresh"] = search()
            return [vector(text) for text in texts]

    memory = Memory.from_workspace(root, config=config, embedding_provider=Embeddings(),
                                   revision_fence=ledger.revision_fence("main"), initialize=False, reindex=False)

    def search():
        hits = {}
        for key in ("target", "control"):
            response = memory.search(fixture[key]["query"], min_score=0.6, corpus="memory",
                                     agent_session_key=fixture["readerSessionKey"])
            if response.get("disabled") or response.get("error"):
                raise ValueError(f"Search failed: {response}")
            hits[key] = [row["path"] for row in response["results"]]
        return hits

    if phase == "forget":
        report = forget_memory_entries(config=config, agent_id="main", origins=ledger,
                                       store=memory.store, session_ids=[fixture["sessionId"]])
        if not report.artifacts["indexChunks"] or (target.exists() and fixture["target"]["query"] in target.read_text(encoding="utf-8")):
            raise AssertionError("Forget did not remove the indexed note")
        return
    if phase == "refresh":
        for key in ("target", "control"):
            note = root / fixture[key]["path"]
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(fixture[key]["text"], encoding="utf-8")
        memory.store.reindex(memory.workspace)
        rows["forgetBeforeRefresh"] = search()
        target.write_text(fixture["target"]["text"] + fixture["edit"], encoding="utf-8")
        try:
            memory.store.reindex(memory.workspace, force=True)
            outcome = "completed"
        except MemoryIndexRevisionConflictError:
            outcome = "revisionConflict"
        rows["forgetAfterRefresh"] = {"refresh": outcome, **search()}
    elif phase == "reopen":
        rows["forgetAfterReopen"] = search()
        memory.store.reindex(memory.workspace, force=True)
        rows["forgetAfterRetry"] = search()
    else:
        raise ValueError(f"Unknown phase {phase}")
    (directory / f"{phase}.json").write_text(json.dumps(rows), encoding="utf-8")


if __name__ == "__main__":
    measure(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
