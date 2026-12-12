import fs from "node:fs/promises";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import type { OpenClawConfig } from "openclaw/plugin-sdk/memory-core-host-engine-foundation";
import { clearRuntimeConfigSnapshot, setRuntimeConfigSnapshot } from "openclaw/plugin-sdk/runtime-config-snapshot";
import { it, vi } from "vitest";
import { runInMemoryTestBackgroundContext } from "./background-context.test-support.js";
import { closeAllMemorySearchManagers, getMemorySearchManager } from "./index.js";
import "./test-runtime-mocks.js";

const provider = vi.hoisted(() => ({ state: "absent", queryFailed: false, queries: 0 }));
vi.mock("./embeddings.js", () => ({
  createEmbeddingProvider: async () => {
    if (provider.state === "failed") throw Object.assign(new Error("Missing embedding credentials"), {
      name: "MissingProviderAuthError", code: "missing-api-key", provider: "openai",
    });
    if (provider.state === "absent") return { requestedProvider: "auto", provider: null,
      providerUnavailableReason: "No embeddings provider available." };
    return { requestedProvider: "auto", provider: { id: "openai", model: "fixture",
      embedBatch: async (texts: string[]) => texts.map(() => [1, 0]),
      embed: async () => {
        provider.queries++;
        if (provider.queryFailed) throw new Error("Query embedding failed");
        return [1, 0];
      },
    }};
  },
  resolveEmbeddingProviderAdapterTransport: () => "remote",
  resolveEmbeddingProviderIndexIdentity: () => undefined,
  resolveEmbeddingProviderFallbackModel: () => "fts-only",
}));

it("reads memory across unavailable, required, and restored embedding providers", async () => {
  const root = process.env.PROVIDER_CASE_DIR!;
  process.env.OPENCLAW_STATE_DIR = path.join(root, "state");
  const workspace = path.join(root, "upstream");
  await fs.mkdir(workspace, { recursive: true });
  await fs.writeFile(path.join(workspace, "MEMORY.md"), await fs.readFile(path.join(root, "note.md")));
  const open = async (selection: string) => {
    await closeAllMemorySearchManagers();
    const cfg = { plugins: { enabled: false }, memory: { backend: "builtin", search: {
      provider: selection, model: "", sources: ["memory"], cache: { enabled: false },
    }}, agents: { defaults: { workspace }, entries: { main: {} } }} as OpenClawConfig;
    setRuntimeConfigSnapshot(cfg);
    const result = await getMemorySearchManager({ cfg, agentId: "main",
      runInBackgroundContext: runInMemoryTestBackgroundContext });
    if (!result.manager) throw new Error(result.error ?? "Manager unavailable");
    return result.manager;
  };
  const hits = async (manager: Awaited<ReturnType<typeof open>>) =>
    (await manager.search("Alpha topic")).map(r => r.path);
  const rows = (file: string) => {
    using db = new DatabaseSync(file, {readOnly: true});
    return db.prepare("SELECT model, text, hex(embedding) AS vector FROM memory_index_chunks ORDER BY id").all();
  };
  const rejected = async (run: () => Promise<unknown>, expected: string) => {
    try { await run(); } catch (e) {
      if (!String(e).includes(expected)) throw e;
      return true;
    }
    return false;
  };
  try {
    provider.state = "failed";
    const required = await open("openai");
    const requiredRejected = await rejected(() => required.sync!({force: true}), "Missing embedding credentials");
    const requiredRows = rows(required.status().dbPath!).length;
    provider.state = "absent";
    const cold = await open("auto");
    const coldPaths = await hits(cold);
    provider.state = "available";
    const indexed = await open("openai");
    await indexed.sync!({force: true});
    const file = indexed.status().dbPath!;
    const semanticRows = rows(file);
    if (!semanticRows.length || semanticRows[0].model !== "fixture") throw new Error("Missing semantic rows");
    provider.queryFailed = true;
    const runtimeRejected = await rejected(() => hits(indexed), "Query embedding failed");
    provider.queryFailed = false;
    provider.state = "absent";
    const absent = await open("auto");
    const syncRejected = await rejected(() => absent.sync!({force: true}), "protect existing vector index");
    const syncPreservedRows = JSON.stringify(rows(file)) === JSON.stringify(semanticRows);
    provider.state = "failed";
    const fallback = await open("auto");
    const fallbackPaths = await hits(fallback);
    provider.state = "available";
    const restored = await open("openai");
    const before = provider.queries;
    const restoredPaths = await hits(restored);
    const restoredQueried = provider.queries > before;
    await fs.writeFile(path.join(root,"observed.json"),JSON.stringify({requiredRejected,
      requiredRows, coldPaths, runtimeRejected, syncRejected, syncPreservedRows,
      fallbackPaths, restoredPaths, restoredQueried}));
  } finally {
    await closeAllMemorySearchManagers();
    clearRuntimeConfigSnapshot();
  }
}, 120_000);
