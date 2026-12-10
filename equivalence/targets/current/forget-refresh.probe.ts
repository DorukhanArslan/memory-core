import fs from "node:fs/promises";
import path from "node:path";
import { createDeferred } from "openclaw/plugin-sdk/extension-shared";
import { setRuntimeConfigSnapshot } from "openclaw/plugin-sdk/runtime-config-snapshot";
import { it, vi } from "vitest";
import { forgetMemoryEntries } from "../memory-forget.js";
import { configureMemoryCoreDreamingStateForTests } from "../test-helpers.js";
import * as embeddings from "./embeddings.js";
import { closeAllMemorySearchManagers, getMemorySearchManager } from "./index.js";
import { runInMemoryTestBackgroundContext } from "./background-context.test-support.js";

it("searches the published index during forget, after refresh, and after reopen", async () => {
  const directory = process.env.FORGET_RESULTS!;
  const phase = process.env.FORGET_PHASE!;
  const fixture = JSON.parse(await fs.readFile(process.env.FORGET_FIXTURE!, "utf8"));
  const root = path.join(directory, "workspace");
  const target = path.join(root, fixture.target.path);
  vi.stubEnv("OPENCLAW_STATE_DIR", path.join(directory, "state"));
  await configureMemoryCoreDreamingStateForTests();
  const cfg = {
    plugins: { enabled: false },
    agents: { defaults: { workspace: root }, entries: { main: { workspace: root } } },
    memory: { search: { provider: "mock", model: "refresh-fixture", sources: ["memory"] as ["memory"],
      rememberAcrossConversations: false, sync: { watch: false }, cache: { enabled: false } } },
  };
  setRuntimeConfigSnapshot(cfg);
  const captured = createDeferred<void>();
  const release = createDeferred<void>();
  const vector = (text: string) => [fixture.target, fixture.control].map(note => Number(text.includes(note.query)));
  vi.spyOn(embeddings, "createEmbeddingProvider").mockResolvedValue({
    requestedProvider: "mock", provider: {
      id: "mock", model: "refresh-fixture",
      embed: async input => vector(typeof input === "string" ? input : input.text),
      embedBatch: async inputs => {
        const texts = inputs.map(input => typeof input === "string" ? input : input.text);
        if (phase === "refresh" && texts.some(text => text.includes(fixture.edit.trim()) && text.includes(fixture.target.query))) {
          captured.resolve();
          await release.promise;
        }
        return texts.map(vector);
      },
    },
  });
  async function open(purpose: "default" | "status") {
    const result = await getMemorySearchManager({ cfg, agentId: "main", purpose,
      runInBackgroundContext: runInMemoryTestBackgroundContext });
    if (!result.manager) throw Error(result.error ?? "No search manager");
    return result.manager;
  }
  const rows: Record<string, unknown> = {};
  let pending: Promise<string> | undefined;
  try {
    if (phase === "refresh") {
      for (const note of [fixture.target, fixture.control]) {
        const file = path.join(root, note.path);
        await fs.mkdir(path.dirname(file), { recursive: true });
        await fs.writeFile(file, note.text);
      }
      const writer = await open("default");
      await writer.sync({ force: true, reason: "fixture-bootstrap" });
    }
    const reader = await open("status"); // Read the persisted generation without triggering a repair.
    async function search() {
      const hits: Record<string, string[]> = {};
      for (const key of ["target", "control"]) {
        const results = await reader.search(fixture[key].query, {
          minScore: 0.6, maxResults: 5, sessionKey: fixture.readerSessionKey, sources: ["memory"],
        });
        hits[key] = results.map(hit => hit.path);
      }
      return hits;
    }
    if (phase === "refresh") {
      rows.forgetBeforeRefresh = await search();
      await fs.appendFile(target, fixture.edit);
      const writer = await open("default");
      pending = writer.sync({ force: true, reason: "fixture-refresh" }).then(() => "completed", error => {
        if (String(error).includes("full reindex was building")) return "revisionConflict";
        throw error;
      });
      await Promise.race([captured.promise, pending.then(() => { throw Error("Refresh missed the edited note"); })]);
      const report = await forgetMemoryEntries({ cfg, agentId: "main", sessionIds: [fixture.sessionId] });
      const remaining = await fs.readFile(target, "utf8").catch(error => {
        if (error.code === "ENOENT") return "";
        throw error;
      });
      if (!report.artifacts.indexChunks || remaining.includes(fixture.target.query)) {
        throw Error("Forget did not remove the indexed note");
      }
      rows.forgetDuringRefresh = await search();
      release.resolve();
      rows.forgetAfterRefresh = { refresh: await pending, ...await search() };
    } else if (phase === "reopen") {
      rows.forgetAfterReopen = await search();
      const writer = await open("default");
      await writer.sync({ force: true, reason: "fixture-retry" });
      rows.forgetAfterRetry = await search();
    } else {
      throw Error("Unknown phase " + phase);
    }
    await fs.writeFile(path.join(directory, phase + ".json"), JSON.stringify(rows));
  } finally {
    release.resolve();
    try { await pending; } finally { await closeAllMemorySearchManagers(); }
  }
}, 120_000);
