from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FeatureFlags:
    """Central switchboard for optional memory-core capabilities.

    Disabled means inert: a disabled capability must not call its backing
    provider, alter scores, or leave side effects. `vector_search=False`
    mirrors OpenClaw's `provider: "none"` FTS-only mode, where keyword
    results keep their full text score and no embedder is ever invoked.

    ``memory`` controls availability of the model-facing search-tool factory.
    It does not gate direct store or Python retrieval calls; hosts may keep
    using those while withholding the model-facing capability.

    `subject_promotion` gates scored consolidation on live subject workspaces
    (`memory_remains.live.SubjectConsolidation`, a Q16 extension without an upstream
    counterpart, off by default): disabled means every call raises before
    touching the subject workspace.

    `curated_memory_writes` gates the memory-remains curation tools
    (`memory_remains.curation.MemoryCurator`, a Q16 extension, on by default):
    disabled means the tools are not offered and every call raises before
    touching the workspace.
    """

    vector_search: bool = True
    text_search: bool = True
    mmr: bool = True
    temporal_decay: bool = True
    subject_promotion: bool = False
    curated_memory_writes: bool = True
    # Resolved host policy for whether the model-facing search tool is offered.
    memory: bool = True

    def __post_init__(self) -> None:
        if not self.vector_search and not self.text_search:
            raise ValueError(
                "at least one of vector_search or text_search must be enabled"
            )
