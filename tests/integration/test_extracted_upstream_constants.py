"""Check the persisted format identifiers and flush defaults against the release source."""
import os
import re
from pathlib import Path

import pytest

from memory_remains._memory_flush_constants import (
    DEFAULT_MEMORY_FLUSH_PROMPT,
    DEFAULT_MEMORY_FLUSH_SOFT_TOKENS,
    SESSION_TOTAL_TOKENS_VERSION,
)
from memory_remains.index.identity import MEMORY_CHUNKING_VERSION


@pytest.mark.skipif(not os.environ.get("OPENCLAW_ORACLE_REPO"), reason="requires the OpenClaw source checkout")
def test_storage_and_flush_constants_match_the_reference_source():
    repo = Path(os.environ["OPENCLAW_ORACLE_REPO"])
    for path, name, value in [
        ("src/config/sessions/types.ts", "SESSION_TOTAL_TOKENS_VERSION", SESSION_TOTAL_TOKENS_VERSION),
        ("packages/memory-host-sdk/src/host/markdown-chunks.ts", "MEMORY_CHUNKING_VERSION", MEMORY_CHUNKING_VERSION),
        ("extensions/memory-core/src/flush-plan.ts", "DEFAULT_MEMORY_FLUSH_SOFT_TOKENS", DEFAULT_MEMORY_FLUSH_SOFT_TOKENS),
    ]:
        source = (repo / path).read_text(encoding="utf-8")
        assert re.search(rf"\bconst {name}\s*=\s*{value}\b", source)
    flush = (repo / "extensions/memory-core/src/flush-plan.ts").read_text(encoding="utf-8")
    instruction, = re.findall(r'"(Do NOT create timestamped variant files[^"]+)"', flush)
    assert instruction in DEFAULT_MEMORY_FLUSH_PROMPT
