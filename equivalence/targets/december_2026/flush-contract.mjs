import { runFlushContract } from "../../flush-contract.mjs";

// The December host makes the combined admission decision in runMemoryFlushIfNeeded.
// There is no exported shouldRunMemoryFlush taking the frozen stand-alone arguments.
export async function observeFlushContract(input, importReference, evidence) {
  if (input.kind === "gate") {
    evidence.retiredOwner = "src/auto-reply/reply/memory-flush.ts#shouldRunMemoryFlush";
    throw new Error("OpenClaw v2026.12.3 retired the stand-alone shouldRunMemoryFlush helper");
  }
  if (!["fresh", "threshold", "error"].includes(input.kind)) {
    throw new Error(`Unsupported trigger helper: ${input.kind}`);
  }
  return runFlushContract(input, owner => {
    // memory-flush.ts re-exports this function from @openclaw/ai/internal/shared.
    const source = input.kind === "threshold" ? "packages/ai/src/utils/compaction-threshold.ts" : owner;
    evidence.sourceImports = [source];
    return importReference(source);
  });
}
