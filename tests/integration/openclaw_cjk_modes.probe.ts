import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { setRuntimeConfigSnapshot } from "openclaw/plugin-sdk/runtime-config-snapshot";
import { closeAllMemorySearchManagers, getMemorySearchManager } from "./index.js";
import { runInMemoryTestBackgroundContext } from "./background-context.test-support.js";

it("reads default and explicit trigram results for the same multilingual Markdown", async () => {
  const root = process.env.CJK_CASE_DIR!;
  const fixture = JSON.parse(await fs.readFile(path.join(root,"queries.json"),"utf8"));
  const results = {};
  for (const mode of ["default", "trigram"]) {
    const workspace = path.join(root,mode);
    const cfg = {plugins:{enabled:false}, agents:{defaults:{workspace}, entries:{main:{workspace}}},
      memory:{search:{provider:"none", sources:["memory"], rememberAcrossConversations:false,
        sync:{watch:false}, store:{databasePath:path.join(root,mode+".sqlite"),
          ...(mode === "trigram" ? {fts:{tokenizer:mode}} : {})}}}};
    setRuntimeConfigSnapshot(cfg);
    const open = async () => {
      const {manager,error} = await getMemorySearchManager({cfg,agentId:"main",purpose:"default",
        runInBackgroundContext:runInMemoryTestBackgroundContext});
      if (!manager) throw new Error(error || "Missing search manager");
      return manager;
    };
    const read = async manager => {
      const rows = {};
      for (const q of fixture) {
        rows[q] = (await manager.search(q,{minScore:0,maxResults:5,sources:["memory"]})).map(
          r => [r.path,r.startLine,r.endLine,r.snippet]);
      }
      return rows;
    };
    const manager = await open();
    try {
      await manager.sync({force:true,reason:"multilingual-notes"});
      const first = await read(manager);
      await closeAllMemorySearchManagers();
      results[mode] = {first,reopened:await read(await open())};
    } finally {await closeAllMemorySearchManagers();}
  }
  await fs.writeFile(path.join(root,"native.json"),JSON.stringify(results));
},120000);
