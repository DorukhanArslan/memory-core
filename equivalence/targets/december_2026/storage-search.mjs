// The December manager uses a compiled scorer for its binary64 candidate. The
// query, stored coordinates and non-finite result transport remain the original fixtures.
import {runVectorScoring} from "../../vector-scoring.mjs";

function coordinate(value) {
  if (typeof value === "number") return value;
  const name = value?.special ?? value;
  if (name === "nan") return NaN;
  if (name === "infinity") return Infinity;
  if (name === "-infinity") return -Infinity;
  throw Error("Unknown vector coordinate in fixture");
}

export async function vectorScoring(input, source) {
  if (input.kind !== "cosine") return runVectorScoring(input, source);
  const codec = await source("packages/memory-host-sdk/src/host/embedding-vector.ts");
  const owner = await source("extensions/memory-core/src/memory/manager-search-scorer.ts");
  const score = owner.createEmbeddingScorer(input.a.map(coordinate))(
    codec.encodeMemoryEmbedding(input.b.map(coordinate)),
  );
  if (Number.isFinite(score)) return {value: score};
  return {nonfinite: Number.isNaN(score) ? "nan" : score > 0 ? "infinity" : "-infinity"};
}
