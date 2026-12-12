import fs from "node:fs/promises";
import path from "node:path";
import { readMemoryHostEventRecords } from "openclaw/plugin-sdk/memory-host-events";
import { it } from "vitest";
import { listMemoryEntryOrigins } from "./memory-entry-origins.js";
import { forgetMemoryEntries } from "./memory-forget.js";
import { recordShortTermRecalls } from "./short-term-promotion-record.js";
import { configureMemoryCoreDreamingStateForTests } from "./test-helpers.js";
import { readStore } from "./short-term-promotion-store.js";

it("persists recall, contributors and forget across repeated reads", async () => {
  await configureMemoryCoreDreamingStateForTests(process.env);
  const root = process.env.RECALL_CASE_DIR!;
  const f = JSON.parse(await fs.readFile(path.join(root, "cases.json"), "utf8"));
  const workspace = (key: string) => path.join(root, "reference", key);
  for (const key of ["main", "other"]) {
    const note = path.join(workspace(key), f.note);
    await fs.mkdir(path.dirname(note), { recursive: true });
    await fs.writeFile(note, `# Notes\n\n${f.fact}\n\nThe team meets at the north pier.\n`);
  }
  const snapshots = {};
  for (const c of f.cases) {
    const nowMs = c.now;
    const workspaceDir = workspace(c.workspace ?? "main");
    if (c.forget) {
      await forgetMemoryEntries({ cfg: {agents: {defaults: {workspace: workspaceDir}}},
        agentId: "main", sessionIds: [c.forget] });
    } else {
      await recordShortTermRecalls({workspaceDir, nowMs, timezone: "UTC", query: c.query,
        results: c.hits, signalType: c.signal ?? "recall", dedupeByQueryPerDay: true});
    }
    const stores = {}, events = {};
    for (const key of ["main", "other"]) {
      stores[key] = (await readStore(workspace(key), new Date(nowMs).toISOString())).entries;
      events[key] = await readMemoryHostEventRecords({workspaceDir: workspace(key)});
    }
    const origins = (await listMemoryEntryOrigins({agentId: "main"})).map(
      o => [o.entryKey, o.agentId, o.sessionId, o.sessionKey, o.originClass, o.observedAt]);
    snapshots[c.name] = {stores, events, origins};
  }
  await fs.writeFile(path.join(root, "observed.json"), JSON.stringify(snapshots));
}, 150_000);
