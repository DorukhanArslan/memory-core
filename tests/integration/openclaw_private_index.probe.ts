import fs from "node:fs/promises";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { resolveOpenClawAgentSqlitePath } from "openclaw/plugin-sdk/sqlite-runtime";
import { upsertSessionEntry } from "openclaw/plugin-sdk/session-store-runtime";
import { appendSessionTranscriptMessageByIdentity, readSessionTranscriptEvents } from "openclaw/plugin-sdk/session-transcript-runtime";
import { expect, it } from "vitest";
import { createManagerIndexFixture } from "./manager-index.test-support.js";
import { closeAllMemorySearchManagers, getMemorySearchManager } from "./index.js";

const host = createManagerIndexFixture({ getMemorySearchManager, closeAllMemorySearchManagers });
it("publishes only ordinary transcripts to the durable index", async () => {
  const root = process.env.PRIVATE_INDEX_DIR!;
  const input = JSON.parse(await fs.readFile(path.join(root, "sessions.json"), "utf8"));
  const cfg = host.createConfig({provider: "none", sources: ["memory", "sessions"],
    sessionMemory: true, vectorEnabled: false});
  const visible: string[] = [];
  for (const { sessionId, sessionKey, marker } of input) {
    const identity = {agentId: "main", sessionId, sessionKey};
    await upsertSessionEntry({...identity, entry: {sessionId, updatedAt: 1}});
    expect(await appendSessionTranscriptMessageByIdentity({...identity,
      message: {role: "user", content: marker, timestamp: 2}})).toBeTruthy();
    expect(JSON.stringify(await readSessionTranscriptEvents(identity))).toContain(marker);
    visible.push(marker);
  }
  const takeSnapshot = () => {
    using db = new DatabaseSync(resolveOpenClawAgentSqlitePath({agentId: "main"}), {readOnly: true});
    const paths = (table: string) => db.prepare(
      "SELECT DISTINCT path FROM " + table + " WHERE source='sessions' ORDER BY path"
    ).all().map(row => row.path);
    const keywords = Object.fromEntries(input.map(({marker}) => [marker, db.prepare(
      "SELECT path FROM memory_index_chunks_fts WHERE memory_index_chunks_fts MATCH ? AND source='sessions' ORDER BY path"
    ).all(marker).map(row => row.path)]));
    return {sources: paths("memory_index_sources"), chunks: paths("memory_index_chunks"), keywords};
  };
  const manager = await host.getFreshManager(cfg);
  await manager.sync({force: true, reason: "cli"});
  const first = takeSnapshot();
  await manager.close();
  await closeAllMemorySearchManagers();
  const reopened = await host.getFreshManager(cfg);
  const persisted = takeSnapshot();
  await reopened.sync({force: true, reason: "cli"});
  await fs.writeFile(path.join(root,"result.json"), JSON.stringify({visible, first, persisted, rebuilt: takeSnapshot()}));
}, 120_000);
