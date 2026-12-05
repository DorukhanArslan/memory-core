"""Direct trigger helpers. Their frozen registrations confer no runtime points."""

from equivalence.flush_contract import run_flush_contract
from memory_core import memory_flush

VERSION = "v2026.12.3"
SOURCE_OWNERS = {
    "fresh": ("src/config/sessions/types.ts", "0701fadaa1c79b5245211c5836c846c5100786ba682456b27b988a0f8e3d8169"),
    "threshold": (
        "packages/ai/src/utils/compaction-threshold.ts",
        "cb2e182ae00773b79b040eff3c960c9e35a772eabf3ee0e2719d77df64ab82d3",
    ),
    "error": (
        "src/auto-reply/reply/memory-flush-errors.ts",
        "b4bd585e19d4ac4277ca5ef29aac60f71246052695ba29ba97164dd536faa307",
    ),
}


def observe_sdk(case):
    data = case["input"]
    kind = data["kind"]
    if kind == "gate":
        entry = data["entry"]
        result = {
            "shouldRun": memory_flush.should_run_memory_flush(
                entry=entry, token_count=data["tokenCount"], threshold=data["threshold"],
                openclaw_version=VERSION,
            ),
            "alreadyFlushed": memory_flush.has_already_flushed_for_current_compaction(entry)
            if entry is not None else None,
        }
    elif kind == "fresh":
        result = memory_flush.resolve_fresh_session_total_tokens(data["entry"], openclaw_version=VERSION)
    elif kind == "threshold":
        params = data["params"]
        result = memory_flush.resolve_compaction_threshold(
            context_window_tokens=params["contextWindowTokens"],
            reserve_tokens_floor=params["reserveTokensFloor"],
            minimum_threshold_tokens=params.get("minimumThresholdTokens"),
            openclaw_version=VERSION,
        )
    elif kind == "error":
        result = run_flush_contract(data, openclaw_version=VERSION)
    else:
        raise ValueError(f"Unsupported trigger helper: {kind}")
    return result, None


def validate_source(case, evidence, sources):
    source, digest = SOURCE_OWNERS[case["input"]["kind"]]
    if case["covers"] or evidence.get("sourceImports") != [source] or sources.get(source) != digest:
        raise ValueError("The registered direct flush diagnostic lacks its pinned source owner")
