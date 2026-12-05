"""Run with an installed memory-core. Each stage starts in a new Python process."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from memory_core import FeatureFlags, Memory, MemoryConfig


def open_memory(root: Path) -> Memory:
    config = MemoryConfig(
        workspace_dir=root, flags=FeatureFlags(vector_search=False), openclaw_version="v2026.12.3"
    )
    return Memory.from_workspace(root, config=config)


def recall(memory: Memory, word: str, expected: str | None) -> None:
    reply = memory.search(word)
    assert {"corpus": "memory", "outcome": "ok"} in reply["corpora"], reply
    hits = reply["results"]
    if expected is None:
        assert not hits, hits
        return
    hit, = hits
    assert hit["path"] == "MEMORY.md" and expected in hit["snippet"], hit
    start, end = hit["startLine"], hit["endLine"]
    assert hit["citation"] == f"MEMORY.md#L{start}-L{end}", hit
    source = memory.get(hit["path"], from_line=start, lines=end - start + 1)
    assert source["status"] == "ok" and expected in source["text"], source


def stage(name: str, root: Path) -> None:
    # The host maps its authenticated users to separate workspaces.
    alice, bob = open_memory(root / "alice"), open_memory(root / "bob")
    curator = alice.curator()
    previous, current = "I prefer espresso.", "I prefer matcha."
    hobby, other = "My hobby is cycling.", "I enjoy cardamom."
    if name == "save":
        writes = [curator.add_memory_entry("Preferences", previous),
                  curator.add_memory_entry("Interests", hobby),
                  bob.curator().add_memory_entry("Preferences", other)]
    elif name == "update":
        recall(alice, "espresso", previous)
        recall(bob, "espresso", None)
        writes = [curator.replace_memory_entry(previous, current)]
        recall(alice, "espresso", None)
        recall(alice, "matcha", current)
    elif name == "forget":
        recall(alice, "matcha", current)
        recall(bob, "matcha", None)
        writes = [curator.remove_memory_entry(current)]
        recall(alice, "matcha", None)
    elif name == "verify":
        recall(alice, "espresso", None)
        recall(alice, "matcha", None)
        text = alice.get("MEMORY.md")
        assert text["status"] == "ok" and previous not in text["text"] and current not in text["text"]
        writes = []
    else:
        raise ValueError(name)
    assert all(write.changed and write.after_write_error is None for write in writes), writes
    recall(alice, "cycling", hobby)
    recall(bob, "cardamom", other)
    recall(alice, "cardamom", None)
    recall(bob, "cycling", None)
    print(f"{name} passed", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        stage(sys.argv[1], Path(sys.argv[2]))
    else:
        with TemporaryDirectory() as workspace:
            for step in ("save", "update", "forget", "verify"):
                subprocess.run([sys.executable, "-I", __file__, step, workspace], check=True)
