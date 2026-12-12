import fs from "node:fs/promises";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { chunkMarkdown } from "openclaw/plugin-sdk/memory-core-host-engine-storage";
import { setRuntimeConfigSnapshot } from "openclaw/plugin-sdk/runtime-config-snapshot";
import { it, vi } from "vitest";
import * as embeddings from "./embeddings.js";
import { closeAllMemorySearchManagers, getMemorySearchManager } from "./index.js";
import { runInMemoryTestBackgroundContext } from "./background-context.test-support.js";

it("reads published rows after each external file change and a manager reopen", async () => {
  const root = process.env.INDEX_CASE_DIR!;
  const f = JSON.parse(await fs.readFile(path.join(root, "fixture.json"), "utf8"));
  const workspace = path.join(root, "workspace");
  const cfg = { plugins: {enabled: false}, agents: {defaults: {workspace}, entries: {main: {workspace}}},
    memory: {search: {provider: "mock", model: "fixture", sources: ["memory"] as ["memory"],
      rememberAcrossConversations: false, sync: {watch: false}, cache: {enabled: false}}} };
  vi.spyOn(embeddings, "createEmbeddingProvider").mockResolvedValue({
    requestedProvider: "mock", provider: {id: "mock", model: "fixture",
      embed: async () => [1, 0], embedBatch: async texts => texts.map(() => [1, 0])},
  });
  setRuntimeConfigSnapshot(cfg);
  const open = async () => {
    const { manager, error } = await getMemorySearchManager({cfg, agentId: "main", purpose: "default",
      runInBackgroundContext: runInMemoryTestBackgroundContext});
    if (!manager) throw new Error(error || "Missing search manager");
    return manager;
  };
  const chunks = f.boundaries.map(c => chunkMarkdown(c.text, c).map(row => [
    row.startLine, row.endLine, row.entryStartLine ?? null, row.entryEndLine ?? null, row.text,
  ]));
  const published = [];
  try {
    let manager = await open();
    for (const step of f.steps) {
      if (step.action === "write") await fs.writeFile(path.join(workspace, step.file), step.text);
      if (step.action === "rename") await fs.rename(path.join(workspace, step.file), path.join(workspace, step.to));
      if (step.action === "delete") await fs.unlink(path.join(workspace, step.file));
      if (step.action === "reopen") {
        await closeAllMemorySearchManagers();
        manager = await open();
      } else {
        await manager.sync({force: true, reason: "paired-external-change"});
      }
      using db = new DatabaseSync(manager.status().dbPath!, {readOnly: true});
      const rows = db.prepare("SELECT path, start_line, end_line, text FROM memory_index_chunks WHERE source='memory' ORDER BY path,start_line,end_line,text").all();
      const find = db.prepare("SELECT DISTINCT path FROM memory_index_chunks_fts WHERE memory_index_chunks_fts MATCH ? AND source='memory' ORDER BY path");
      published.push({rows, hits: f.terms.map(term => find.all(term).map(row => row.path))});
    }
    await fs.writeFile(path.join(root, "result.json"), JSON.stringify({chunks, published}));
  } finally {
    await closeAllMemorySearchManagers();
    vi.restoreAllMocks();
  }
}, 150_000);
