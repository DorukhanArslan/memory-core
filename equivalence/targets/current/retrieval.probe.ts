import fs from "node:fs/promises";
import path from "node:path";
import { expect, it, vi } from "vitest";
import { buildMemorySearchPresentation } from "../tools.citations.js";
import { createManagerIndexFixture } from "./manager-index.test-support.js";

const { closeAllMemorySearchManagers, getMemorySearchManager } = await import("./index.js");
const embeddings = await import("./embeddings.js");
const host = createManagerIndexFixture({ getMemorySearchManager, closeAllMemorySearchManagers });
type Input = { text: string; vector: number[] };
const fixture: {
  nowMs: number;
  documents: (Input & { path: string })[];
  queries: Record<string, Input & { minScore: number; maxResults: number }>;
} = JSON.parse(await fs.readFile(process.env.RETRIEVAL_FIXTURE!, "utf8"));

it("compares persisted vector and hybrid retrieval with fixed embeddings", async () => {
  const documents = new Map(fixture.documents.map((row) => [row.text, row.vector]));
  const queries = new Map(Object.values(fixture.queries).map((row) => [row.text, row.vector]));
  const indexed = new Set<string>();
  const queried = new Set<string>();
  function vector(table: Map<string, number[]>, text: string) {
    const value = table.get(text.trim());
    if (!value) throw new Error("Unknown embedding input: " + text);
    return value;
  }
  vi.spyOn(embeddings, "createEmbeddingProvider").mockResolvedValue({
    requestedProvider: "mock",
    provider: {
      id: "mock", model: "retrieval-fixture",
      embed: async (input) => {
        const text = typeof input === "string" ? input : input.text;
        queried.add(text);
        return vector(queries, text);
      },
      embedBatch: async (inputs) => inputs.map((input) => {
        const text = typeof input === "string" ? input : input.text;
        indexed.add(text.trim());
        return vector(documents, text);
      }),
    },
  });
  // The upstream test fixture seeds one unrelated note.
  await fs.unlink(path.join(host.paths.memory, "2026-01-12.md"));
  for (const row of fixture.documents) {
    await fs.writeFile(path.join(host.paths.workspace, row.path), row.text);
  }
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(fixture.nowMs);
  const cfg = host.createConfig({ provider: "mock", model: "retrieval-fixture",
                                  sources: ["memory"], cacheEnabled: false });
  const observations: Record<string, unknown> = {};
  for (const reopen of [false, true]) {
    indexed.clear();
    queried.clear();
    const manager = await host.getFreshManager(cfg);
    try {
      if (!reopen) await manager.sync({ force: true, reason: "fixture-bootstrap" });
      const fts = Reflect.get(manager, "fts") as { available: boolean };
      expect(fts.available).toBe(true);
      for (const mode of ["hybrid", "vector"]) {
        // This release enables hybrid search by default and uses vector-only search when FTS is unavailable.
        fts.available = mode === "hybrid";
        const samples: Record<string, unknown> = {};
        for (const [name, query] of Object.entries(fixture.queries)) {
          const hits = await manager.search(query.text, { minScore: query.minScore, maxResults: query.maxResults });
          samples[name] = [...buildMemorySearchPresentation(hits, true).values()].map(
            ({ path, startLine, endLine, snippet, score, citation, source }) =>
              ({ path, startLine, endLine, snippet, score, citation, source }),
          );
          if (!reopen) observations[mode + name] = samples[name];
        }
        if (reopen) observations[mode + "Reopen"] = samples;
      }
      expect(manager.status().vector?.index?.state).toBe("complete");
      expect(queried).toEqual(new Set(queries.keys()));
      expect(indexed).toEqual(new Set(reopen ? [] : documents.keys()));
    } finally {
      await manager.close();
      await closeAllMemorySearchManagers();
    }
  }
  await fs.writeFile(path.join(process.env.RETRIEVAL_RESULTS!, "retrieval-results.json"), JSON.stringify(observations));
}, 120_000);
