"""Read the same Markdown file through the public memory_get tool on both systems."""

import json

from memory_remains.config import MemoryConfig
from memory_remains.tools.common import MemoryToolInputError
from memory_remains.tools.memory_get import execute_memory_get_tool


def test_memory_get_handles_utf16_paging_and_read_scope(tmp_path, run_openclaw_probe):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("😀abc\nnext line\nlast\n", encoding="utf-8")
    (root / "README.md").write_text("Outside memory scope.")
    cases = [
        (1, {"path": "MEMORY.md"}), (2, {"path": "MEMORY.md"}), (3, {"path": "MEMORY.md"}),
        (5, {"path": "MEMORY.md"}), (100, {"path": "MEMORY.md", "from": 2, "lines": 1}),
        (100, {"path": "MEMORY.md", "from": 3}), (100, {"path": "MEMORY.md", "from": 4}),
        (100, {"path": "README.md"}), (100, {"path": "memory/missing.md"}),
        (100, {"path": "MEMORY.md", "lines": -1}),
    ]
    sdk = []
    for limit, args in cases:
        try:
            result = execute_memory_get_tool(MemoryConfig(workspace_dir=root, memory_get_max_chars=limit), args)
        except MemoryToolInputError as exc:
            result = {"inputError": str(exc), "status": exc.status}
        sdk.append(result)
    assert sdk[0]["text"].startswith("\n") and sdk[1]["text"].startswith("😀\n")
    assert sdk[3]["nextFrom"] == 2 and sdk[4]["nextFrom"] == 3
    assert sdk[7]["status"] == "error" and not sdk[7]["text"]
    assert sdk[-1]["status"] == 400
    (tmp_path / "cases.json").write_text(json.dumps(cases))
    run_openclaw_probe(tmp_path, "extensions/memory-core/src", "openclaw_memory_get.probe.ts", GET_CASE_DIR=str(tmp_path))
    native = json.loads((tmp_path / "native.json").read_bytes())
    for case, observed, reference in zip(cases, sdk, native, strict=True):
        assert observed == reference, case
