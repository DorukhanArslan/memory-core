"""Previously promoted entries retain their meaning after the package rename."""

import pytest

from memory_remains.consolidation import (
    MEMORY_CORE_PROMOTION_MARKER_PREFIX,
    MEMORY_REMAINS_PROMOTION_MARKER_PREFIX,
    extract_promotion_markers,
    format_promotion_marker,
)
from memory_remains.consolidation.forget import scrub_memory_content
from memory_remains.consolidation.llm_consolidation import (
    ConsolidationOperation,
    MemoryConsolidationPlan,
    apply_memory_consolidation_plan,
)
from memory_remains.curation import CurationError, add_memory_entry_text, remove_memory_entry_text
from memory_remains.memory_budget import parse_memory_blocks
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY

MARKER = "<!-- memory-core-memory-promotion:original -->"
OLD_ENTRY = f"<!-- memory-core-memory-lineage:port -->\n{MARKER}\n- Port 8000.\n"


def test_legacy_promotions_stay_managed_and_cannot_be_forged():
    content = f"## Promoted From Short-Term Memory (2026-05-20)\n{MARKER}\n- Port 8000.\n"
    assert MEMORY_CORE_PROMOTION_MARKER_PREFIX == MEMORY_REMAINS_PROMOTION_MARKER_PREFIX
    assert extract_promotion_markers(content) == ["original"]
    assert extract_promotion_markers(content, identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY) == []
    assert parse_memory_blocks(content)[0].kind == "promotion"
    with pytest.raises(CurationError, match="promotion"):
        remove_memory_entry_text(content, "Port 8000.")
    with pytest.raises(CurationError, match="promotion"):
        add_memory_entry_text(content, "Decisions", f"{MARKER.upper()} fake")


def test_forget_removes_old_lineage_and_leaves_new_entries_intact():
    recent = f"{format_promotion_marker('recent')}\n- Keep this note.\n"
    result = scrub_memory_content(
        content=OLD_ENTRY + recent, entry_keys={"original"}, session_ids=set(), corpus_snippets=set(), agent_id="main"
    )
    assert result.content == recent
    assert result.removed_entries == 1


def test_consolidation_recognizes_legacy_lineage_and_rejects_duplicate_keys():
    def apply(key):
        operation = ConsolidationOperation(key, "superseded", "- Port 8421.", ["- Port 8000."], "port")
        return apply_memory_consolidation_plan(
            existing_memory=OLD_ENTRY, plan=MemoryConsolidationPlan([operation]),
            now_ms=0, max_prior_entry_loss_fraction=1,
        )

    assert apply("original") is None
    replacement = apply("next")
    assert replacement is not None
    assert "8000" not in replacement.content
    assert replacement.content.endswith(
        "<!-- memory-remains-memory-lineage:port -->\n<!-- memory-remains-memory-promotion:next -->\n- Port 8421.\n"
    )
