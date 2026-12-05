"""December ranking keeps pre-decay eligibility and the original vector candidate window."""
from dataclasses import asdict, replace

from memory_core.index.hybrid import (
    HybridKeywordResult, HybridResult, HybridVectorResult, merge_hybrid_results, select_hybrid_search_results,
)


def test_keyword_scores_are_scaled_only_against_returnable_entries():
    def keyword(identifier, score, **fields):
        return HybridKeywordResult(identifier, identifier, 1, 2, "memory", identifier, score, **fields)

    rows = merge_hybrid_results(
        vector=[HybridVectorResult("anchor", "anchor", 1, 2, "memory", "anchor", 0.5)],
        keyword=[keyword("strong", 0.8), keyword("weaker", 0.5),
                 keyword("invalid", 0.99, project_key="!invalid-project-annotation")],
        vector_weight=0.5, text_weight=0.5, openclaw_version="v2026.12.3",
    )
    by_path = {r.path: r.to_payload() for r in rows}
    assert set(by_path) == {"anchor", "strong", "weaker"}
    assert by_path["weaker"]["textScore"] == 0.5
    assert by_path["strong"]["eligibilityScore"] == 0.25
    assert abs(by_path["weaker"]["eligibilityScore"] - 0.0625) < 1e-15


def test_september_and_selected_rows_keep_the_original_typed_search_shape():
    keyword = HybridKeywordResult("k", "MEMORY.md", 1, 2, "memory", "saved fact", 0.8)

    def merge(version):
        return merge_hybrid_results(
            vector=[], keyword=[keyword], vector_weight=0.5, text_weight=0.5, openclaw_version=version,
        )

    september, = merge("v2026.9.9")
    assert "eligibility_score" not in asdict(september)
    december, = merge("v2026.12.3")
    assert replace(december, score=0).to_payload()["eligibilityScore"] == december.eligibility_score
    final, = select_hybrid_search_results(merged=[december], keyword=[keyword], vector_candidates=[],
                                          min_score=0, max_results=1, openclaw_version="v2026.12.3")
    assert vars(final).keys() == asdict(september).keys()
    assert "eligibilityScore" not in final.to_payload()


def test_selection_keeps_completed_keyword_hit_and_hides_private_score():
    def row(path, score, **fields):
        return HybridResult(path, 1, 2, score, 0.2, 0.4, path, "memory", **fields)

    aged = row("dated", 0.01, eligibility_score=0.8)
    completed = row("completed", 0.1, eligibility_score=0.2)
    top_vector = row("original", 0.1, eligibility_score=0.2)
    old_shape = row("no private score", 0.9)
    selected = select_hybrid_search_results(
        merged=[old_shape, aged, completed, top_vector], keyword=[old_shape, completed, top_vector],
        vector_candidates=[aged, top_vector], min_score=0.6, max_results=4, openclaw_version="v2026.12.3",
    )
    assert [r.path for r in selected] == ["dated", "completed"]
    assert all("eligibilityScore" not in r.to_payload() for r in selected)
    assert aged.to_payload()["eligibilityScore"] == 0.8
