"""Read the committed index after filesystem changes without a search or refresh."""

import json
import time

from memory_remains import FeatureFlags, MemoryConfig
from memory_remains.host.managed_index import ManagedSQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


def test_watcher_publishes_without_search_and_keeps_reopened_rows(tmp_path, run_openclaw_probe):
    note = "memory/note.md"
    renamed = "memory/moved.md"
    steps = [
        ("create", note, "Amethyst note."),
        ("edit", note, "Cobalt note."),
        ("replace", note, "Copper note."),
        ("rename", note, renamed),
        ("delete", renamed, None),
        ("replace root", "memory/fresh.md", "Indigo note."),
        ("reopen", None, None),
    ]
    expected = {"MEMORY.md": "Evergreen note."}
    root = tmp_path / "sdk"
    (root / "memory").mkdir(parents=True)
    (root / "MEMORY.md").write_text(expected["MEMORY.md"])
    (root / "outside.md").write_text("Outside the index.")
    workspace = MemoryWorkspace(root, index_sources=("memory",))
    cfg = MemoryConfig(root, store_path=tmp_path / "sdk.sqlite", flags=FeatureFlags(vector_search=False))

    def open_store():
        return ManagedSQLiteMemoryStore(cfg, workspace, memory_publication="on-search")

    store = open_store()
    samples = []
    try:
        store.reindex(workspace)
        for action, name, value in steps:
            if action in ("create", "edit"):
                (root / name).write_text(value)
                expected[name] = value
            elif action == "replace":
                (root / "replacement.tmp").write_text(value)
                (root / "replacement.tmp").replace(root / name)
                expected[name] = value
            elif action == "rename":
                (root / name).rename(root / value)
                expected[value] = expected.pop(name)
            elif action == "delete":
                (root / name).unlink()
                del expected[name]
            elif action == "replace root":
                (root / "memory").rename(root / "retired")
                (root / "memory").mkdir()
                (root / name).write_text(value)
                expected[name] = value
            else:
                store.close()
                store = open_store()
            rows = []
            goal = sorted(expected.items())
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                rows = [(row["path"], row["text"]) for row in store.read_published_index()["chunks"]]
                if sorted(rows) == goal:
                    break
                time.sleep(0.05)
            assert sorted(rows) == goal, action
            samples.append({"action": action, "name": name, "value": value, "expected": goal})
    finally:
        store.close()
    (tmp_path / "input.json").write_text(json.dumps(samples))
    run_openclaw_probe(tmp_path, "extensions/memory-core/src/memory", "openclaw_index_watch.probe.ts",
                       WATCH_CASE_DIR=str(tmp_path), OPENCLAW_STATE_DIR=str(tmp_path / "state"))
    reference = json.loads((tmp_path / "observed.json").read_bytes())
    assert reference == [list(map(list, sample["expected"])) for sample in samples]
