import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { resolveOpenClawAgentSqlitePath } from "openclaw/plugin-sdk/sqlite-runtime";
import { upsertSessionEntry } from "openclaw/plugin-sdk/session-store-runtime";
import {
  appendSessionTranscriptMessageByIdentity,
  publishSessionTranscriptUpdateByIdentity,
} from "openclaw/plugin-sdk/session-transcript-runtime";
import { expect, it, vi } from "vitest";
import { MemoryIndexManager } from "./manager.js";
import { createManagerIndexFixture } from "./manager-index.test-support.js";
import { closeAllMemorySearchManagers, getMemorySearchManager } from "./index.js";

const fixture = JSON.parse(readFileSync(process.env.INDEX_FIXTURE!, "utf8"));
const host = createManagerIndexFixture({ getMemorySearchManager, closeAllMemorySearchManagers });

it("observes published session keyword hits without issuing a search or forcing a sync after append", async () => {
  writeFileSync(join(host.paths.workspace, "MEMORY.md"), fixture.memoryNote);
  const cfg = host.createConfig({
    provider: "none",
    sources: ["memory", "sessions"],
    sessionMemory: true,
    vectorEnabled: false,
  });
  const target = (id: string) => ({
    agentId: "main",
    sessionId: id,
    sessionKey: "agent:main:dm:" + id,
  });
  for (const { id } of [fixture.first, fixture.second]) {
    await upsertSessionEntry({ ...target(id), entry: { sessionId: id, updatedAt: 1 } });
  }
  type Work = {
    ensureSessionStartupCatchup(): Promise<void>;
    processSessionUpdateBatch(): Promise<void>;
  };
  // These spies call through. Await only work admitted by startup or by the real scheduler.
  const proto = MemoryIndexManager.prototype as unknown as Work;
  const startup = vi.spyOn(proto, "ensureSessionStartupCatchup");
  const batches = vi.spyOn(proto, "processSessionUpdateBatch");
  const manager = await host.getFreshManager(cfg);
  await Promise.all(startup.mock.results.map((call) => call.value));
  await manager.sync({ force: true, reason: "fixture-bootstrap" });
  const dbPath = resolveOpenClawAgentSqlitePath({ agentId: "main" });
  function observe() {
    using db = new DatabaseSync(dbPath, { readOnly: true });
    const hits = db.prepare(
      "SELECT path FROM memory_index_chunks_fts WHERE memory_index_chunks_fts MATCH ? AND source = 'sessions' ORDER BY path",
    );
    return Object.fromEntries(
      fixture.queries.map((q: string) => [q, hits.all(q).map((row) => row.path)]),
    );
  }
  {
    using db = new DatabaseSync(dbPath, { readOnly: true });
    expect(
      db
        .prepare(
          "SELECT path FROM memory_index_chunks_fts WHERE memory_index_chunks_fts MATCH 'compass' AND source = 'memory'",
        )
        .all(),
    ).toEqual([{ path: "MEMORY.md" }]);
  }
  vi.useFakeTimers({
    toFake: ["performance", "setTimeout", "clearTimeout"],
    shouldClearNativeTimers: true,
  });
  let now = 0;
  async function advance(at: number) {
    await vi.advanceTimersByTimeAsync(at - now);
    now = at;
    await Promise.all(batches.mock.results.map((call) => call.value));
  }
  async function append(id: string, text: string) {
    const saved = await appendSessionTranscriptMessageByIdentity({
      ...target(id),
      message: { role: "user", content: text, timestamp: Date.now() },
    });
    expect(saved).toBeTruthy();
    // The transcript owner exposes append and index notification as separate operations.
    await publishSessionTranscriptUpdateByIdentity(target(id));
  }
  const timing = [];
  await append(fixture.first.id, fixture.first.text);
  await advance(fixture.secondAtMs);
  await append(fixture.second.id, fixture.second.text);
  await append(fixture.first.id, fixture.append);
  for (const at of fixture.sampleAtMs) {
    await advance(at);
    timing.push({ atMs: at, hits: observe() });
  }

  await advance(fixture.settleAtMs);
  const settled = observe();
  await manager.close();
  await append(fixture.first.id, fixture.whileClosed);
  const closed = observe();
  await host.getFreshManager(cfg);
  await Promise.all(startup.mock.results.map((call) => call.value));
  await advance(now + fixture.restartWindowMs);
  const reopened = observe();
  vi.useRealTimers();
  writeFileSync(
    join(process.env.INDEX_RESULTS!, "session-index-results.json"),
    JSON.stringify({
      sessionIndexPublicationTiming: timing,
      sessionIndexAfterQuietPeriod: settled,
      sessionIndexWhileClosed: closed,
      sessionIndexAfterReopen: reopened,
    }),
  );
}, 120_000);
