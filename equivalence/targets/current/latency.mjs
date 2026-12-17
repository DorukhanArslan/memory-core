// A resident Node peer for the v2026.12.4 npm build. Keep diagnostics off the JSON pipe.
import { AsyncLocalStorage } from "node:async_hooks";
import { join } from "node:path";
import { createInterface } from "node:readline";

const [dist, workspace] = process.argv.slice(2);
const send = data => process.stdout.write(JSON.stringify(data) + "\n");
const now = () => performance.now();
const started = now();
const { createMemoryRuntime } = await import(join(dist, "extensions/memory-core/runtime-api.js"));
const { createMemorySearchTool, createMemoryGetTool } = await import(join(dist, "tools-Birv_8aH.mjs"));
const loaded = now();
const cfg = {
  agents: { defaults: { workspace }, entries: { main: { workspace } } },
  plugins: { enabled: false },
  memory: { backend: "builtin", citations: "on", search: {
    provider: "none", sources: ["memory"], rememberAcrossConversations: false,
    sync: { watch: false }, cache: { enabled: false }, store: { vector: { enabled: false } },
  } },
};
const runInBackgroundContext = AsyncLocalStorage.snapshot();
const runtime = createMemoryRuntime({ runInBackgroundContext });
const opts = { config: cfg, agentId: "main", runInBackgroundContext };
const search = createMemorySearchTool(opts);
const get = createMemoryGetTool(opts);
const { manager, error } = await runtime.getMemorySearchManager({ cfg, agentId: "main" });
if (!manager || !search || !get) throw Error(error || "Memory tools unavailable");
const opened = now();
try {
  await manager.sync({ reason: "manual" });
  send({ load: loaded - started, open: opened - loaded, index: now() - opened });
  let id = 0;
  for await (const line of createInterface({ input: process.stdin })) {
    const { query, path } = JSON.parse(line);
    const t = now();
    const { details } = query
      ? await search.execute(String(++id), { query, corpus: "memory", minScore: 0, maxResults: 5 })
      : await get.execute(String(++id), { path, from: 1, lines: 4 });
    send({ inside: now() - t, details });
  }
} finally {
  await runtime.closeAllMemorySearchManagers();
}
process.exit(0);
