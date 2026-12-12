import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { mergeHybridResults, selectHybridSearchResults } from "./hybrid.js";

it("ranks and selects each shared candidate set", async () => {
  const root = process.env.RANKING_CASE_DIR!;
  const fixture = JSON.parse(await fs.readFile(path.join(root, "cases.json"), "utf8"));
  const observations = {};
  for (const row of fixture.cases) {
    const merged = await mergeHybridResults({
      vector: fixture.vector, keyword: fixture.keyword, vectorWeight: row.vectorWeight,
      textWeight: row.textWeight, mmr: row.mmr, temporalDecay: row.decay,
      sessionSourceMtimes: new Map(Object.entries(fixture.mtimes)), nowMs: fixture.now,
      activeProjectKeys: row.projects,
    });
    observations[row.name] = {
      merged, selected: selectHybridSearchResults({ merged, keyword: fixture.keyword,
        vectorCandidates: fixture.vector, minScore: row.minScore, maxResults: row.limit }),
    };
  }
  await fs.writeFile(path.join(root, "observations.json"), JSON.stringify(observations));
});
