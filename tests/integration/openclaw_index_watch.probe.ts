import fs from "node:fs/promises";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { setTimeout as delay } from "node:timers/promises";
import { setRuntimeConfigSnapshot } from "openclaw/plugin-sdk/runtime-config-snapshot";
import { expect, it } from "vitest";
import { configureMemoryCoreDreamingStateForTests } from "../test-helpers.js";
import { runInMemoryTestBackgroundContext } from "./background-context.test-support.js";
import { closeAllMemorySearchManagers, getMemorySearchManager } from "./index.js";

it("observes external file replacement, rename and removal through a running manager", async () => {
  const root = process.env.WATCH_CASE_DIR!;
  const steps = JSON.parse(await fs.readFile(path.join(root, "input.json"), "utf8"));
  const workspace = path.join(root, "native");
  await fs.mkdir(path.join(workspace, "memory"), {recursive: true});
  await fs.writeFile(path.join(workspace, "MEMORY.md"), "Evergreen note.");
  await fs.writeFile(path.join(workspace, "outside.md"), "Outside the index.");
  const cfg = {plugins: {enabled: false}, agents: {defaults: {workspace}, entries: {main: {workspace}}},
    memory: {search: {provider: "none", sources: ["memory"], sync: {watch: true},
                      store: {vector: {enabled: false}}}}};
  await configureMemoryCoreDreamingStateForTests();
  setRuntimeConfigSnapshot(cfg);
  const open = async () => {
    const {manager, error} = await getMemorySearchManager({cfg, agentId: "main", purpose: "default",
      runInBackgroundContext: runInMemoryTestBackgroundContext});
    if (!manager) throw new Error(error || "Missing search manager");
    return manager;
  };
  const observed = [];
  try {
    let manager = await open();
    await manager.sync({reason: "initial", force: true});
    for (const {action, name, value, expected} of steps) {
      const file = name && path.join(workspace, name);
      if (action === "create" || action === "edit") await fs.writeFile(file, value);
      if (action === "replace") {
        const temp = path.join(workspace, "replacement.tmp");
        await fs.writeFile(temp, value);
        await fs.rename(temp, file);
      }
      if (action === "rename") await fs.rename(file, path.join(workspace, value));
      if (action === "delete") await fs.unlink(file);
      if (action === "replace root") {
        await fs.rename(path.join(workspace, "memory"), path.join(workspace, "retired"));
        await fs.mkdir(path.join(workspace, "memory"));
        await fs.writeFile(file, value);
      }
      if (action === "reopen") {
        await closeAllMemorySearchManagers();
        manager = await open();
      }
      const deadline = Date.now() + 30_000;
      let rows = [];
      do {
        using db = new DatabaseSync(manager.status().dbPath!, {readOnly: true});
        rows = db.prepare("SELECT path,text FROM memory_index_chunks WHERE source='memory' ORDER BY path,start_line")
          .all().map(row => [row.path, row.text]);
        if (JSON.stringify(rows) === JSON.stringify(expected)) break;
        await delay(100);
      } while (Date.now() < deadline);
      expect(rows, action).toEqual(expected);
      observed.push(rows);
    }
    await fs.writeFile(path.join(root, "observed.json"), JSON.stringify(observed));
  } finally {
    await closeAllMemorySearchManagers();
  }
}, 240_000);
