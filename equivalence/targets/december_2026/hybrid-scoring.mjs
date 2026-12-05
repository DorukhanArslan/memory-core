// December selects by the original vector window. Completed keyword similarities
// are eligible for merging but do not establish membership in that window.
import { runHybridScoring } from "../../hybrid-scoring.mjs";

export async function hybridScoring(input, source, releaseSdk) {
  let merged;
  if (input.kind === "select") {
    // A directly supplied row predating December genuinely lacks eligibilityScore.
    merged = structuredClone(input.merged);
  } else if (input.kind === "merge" || input.kind === "merge-select") {
    const foundation = await releaseSdk("memory-core-host-engine-foundation");
    const { mmr, temporalDecay } = foundation.resolveMemorySearchConfig({}, "main").query.hybrid;
    // Input options in the historical catalog are partial manager settings. December
    // requires all resolved fields, even when the caller changes only `enabled`.
    ({ merged } = await runHybridScoring({
      ...input, kind: "merge", mmr: { ...mmr, ...input.mmr },
      temporalDecay: { ...temporalDecay, ...input.temporalDecay },
    }, source));
    if (input.kind === "merge") return { merged };
  } else {
    throw Error("Unknown hybrid scoring input kind");
  }
  const owner = await source("extensions/memory-core/src/memory/hybrid.ts");
  const selection = { merged, keyword: structuredClone(input.keyword),
    maxResults: input.maxResults, minScore: input.minScore };
  if (Object.hasOwn(input, "vectorCandidates")) {
    selection.vectorCandidates = structuredClone(input.vectorCandidates);
  } else if (input.kind === "merge-select") {
    selection.vectorCandidates = structuredClone(input.vector);
  }
  const selected = owner.selectHybridSearchResults(selection);
  return input.kind === "select" ? { selected } : { merged, selected };
}
