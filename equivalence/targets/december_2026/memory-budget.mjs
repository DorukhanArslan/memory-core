// Original memory-budget/promotion owners. No compaction or apply decisions live here.
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { registerHooks } from "node:module";
import { isMainThread } from "node:worker_threads";
import { mock } from "node:test";
import { createHash } from "node:crypto";
import { mapGetFixturePaths } from "../../get-contract-runtime.mjs";

import { errorValue, allFiles, tree, physical, documents } from "../../memory-budget-runtime.mjs";

async function runMemoryBudgetRuntime(input, runtimeConfig) {
  if (!["memory-budget", "memory-budget-apply"].includes(input.kind) || !Number.isFinite(input.nowMs)
      || !path.isAbsolute(runtimeConfig.runtimeRoot) || !path.isAbsolute(runtimeConfig.evidenceDirectory)) {
    throw Error("Memory budget requires one explicit profile and owned absolute runtime/evidence roots");
  }
  const fields = input.kind === "memory-budget" ? ["cases", "kind", "nowMs"]
    : ["candidates", "files", "kind", "nowMs", "options", "recall"];
  if (Object.keys(input).sort().join() !== fields.sort().join() || input.kind === "memory-budget-apply" &&
      Object.keys(input.options).sort().join() !== ["timezone", "memoryFileMaxChars", "maxPriorEntryLossFraction", "minScore",
        "minRecallCount", "minUniqueQueries", "limit"].sort().join()) {
    throw Error("The ordinary budget profile cannot borrow model, host or other runtime options");
  }
  await fs.mkdir(runtimeConfig.evidenceDirectory, { recursive: true });
  const root = await fs.mkdtemp(path.join(runtimeConfig.evidenceDirectory, "native-memory-budget-"));
  const previous = Object.fromEntries(["OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH"].map((key) => [key, process.env[key]]));
  process.env.OPENCLAW_STATE_DIR = path.join(root, "state");
  process.env.OPENCLAW_CONFIG_PATH = path.join(root, "config.json");
  await fs.mkdir(process.env.OPENCLAW_STATE_DIR);
  const config = { logging: { level: "silent", consoleLevel: "silent", file: path.join(root, "native.log") } };
  await fs.writeFile(process.env.OPENCLAW_CONFIG_PATH, JSON.stringify(config));
  const oldDate = Date, oldTimeout = setTimeout, oldPerformance = performance.now;
  const imp = (relative) => import(pathToFileURL(path.join(runtimeConfig.runtimeRoot, relative)).href);
  if (input.kind === "memory-budget-apply") {
    // The December host captures Date.now for its physical lease before a budget operation.
    // Its renewal worker uses the system clock even when node:test fixes the business date.
    const owner = "dist/gateway-state-owner-BmNcjKoG.mjs";
    await imp(owner);
    runtimeConfig.diagnostic.stateOwnerClock = { owner, systemTimeMs: Date.now() };
  }
  mock.timers.enable({ apis: ["Date"], now: input.nowMs });
  const raw = { kind: input.kind, input: structuredClone(input), fixtureBase: root, pid: process.pid, ppid: process.ppid,
    runtime: { execPath: process.execPath, nodeVersion: process.version, icuVersion: process.versions.icu,
      unicodeVersion: process.versions.unicode, sha256: createHash("sha256").update(await fs.readFile(process.execPath)).digest("hex") },
    config, ownedEnvironment: { OPENCLAW_STATE_DIR: process.env.OPENCLAW_STATE_DIR, OPENCLAW_CONFIG_PATH: process.env.OPENCLAW_CONFIG_PATH },
    clock: { owner: "node:test", apis: ["Date"], nowMs: Date.now(), dateConstructorReplaced: Date !== oldDate,
      setTimeoutUnchanged: setTimeout === oldTimeout, performanceNowUnchanged: performance.now === oldPerformance }, calls: [] };
  runtimeConfig.diagnostic.raw = raw;
  let publicResult;
  try {
    if (input.kind === "memory-budget") {
      const budget = await imp("dist/memory-budget-CRyABw9N.mjs");
      raw.constants = { defaultMemoryFileMaxChars: budget.t };
      const rows = [];
      for (const item of input.cases) {
        try {
          const result = budget.n(item.params);
          raw.calls.push({ operation: "compactMemoryForBudget", params: item.params, result });
          rows.push({ id: item.id, result });
        } catch (error) {
          raw.calls.push({ operation: "compactMemoryForBudget", params: item.params, error: errorValue(error) });
          rows.push({ id: item.id, error: errorValue(error) });
        }
      }
      publicResult = { provider: "none", defaultMemoryFileMaxChars: budget.t, cases: rows };
    } else {
      const workspace = path.join(root, "workspace");
      await fs.mkdir(workspace);
      for (const [relative, text] of Object.entries(input.files)) {
        if (path.isAbsolute(relative) || relative.split(/[\\/]/).includes("..")) throw Error("Literal document escaped owned workspace");
        const filename = path.join(workspace, relative);
        await fs.mkdir(path.dirname(filename), { recursive: true });
        await fs.writeFile(filename, text);
        raw.calls.push({ operation: "write", path: filename, text });
      }
      const state = await imp("dist/dreaming-state-Cet9ZTRp.mjs");
      const keyed = await imp("dist/plugin-sdk/plugin-state-store-runtime.js");
      raw.keyedStoreRequests = [];
      const configured = state.f((options) => {
        // The actual store receives only the named fixture environment. It is retained in full.
        const env = Object.fromEntries(["HOME", "OPENCLAW_HOME", "OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH", "TMPDIR",
          "FS_SAFE_NATIVE_MODE"].filter(key => process.env[key] !== undefined).map(key => [key,process.env[key]]));
        const request = { ...options, env };
        raw.keyedStoreRequests.push({ pluginId: "memory-core", request: structuredClone(request) });
        return keyed.createPluginStateKeyedStore("memory-core", request);
      });
      raw.calls.push({ operation: "configureMemoryCoreDreamingState", factory: "createPluginStateKeyedStore", pluginId: "memory-core",
        returnedUndefined: configured === undefined });
      const recall = await imp("dist/dreaming-dreams-file-BDSlVgsf.mjs");
      const seed = structuredClone(input.recall);
      const before = structuredClone(seed);
      const seedReturn = await recall.S(workspace, seed);
      raw.calls.push({ operation: "writeStore", workspaceDir: workspace, valueBefore: before, valueAfter: seed,
        returnedUndefined: seedReturn === undefined });
      const promotion = await imp("dist/short-term-promotion-CaW2XC84.mjs");
      const request = { workspaceDir: workspace, nowMs: input.nowMs, candidates: input.candidates, ...input.options };
      try {
        const result = await promotion.o(request);
        raw.calls.push({ operation: "applyShortTermPromotions", request, result });
        publicResult = { provider: "none", result };
      } catch (error) {
        raw.calls.push({ operation: "applyShortTermPromotions", request, error: errorValue(error) });
        publicResult = { provider: "none", error: errorValue(error) };
      }
      const events = await imp("dist/memory-host-events-DMiIqc6B.mjs");
      const storeResult = await recall.v(workspace, new Date(input.nowMs).toISOString());
      const eventRecords = await events.n({ workspaceDir: workspace, env: process.env });
      raw.calls.push({ operation: "readStore", workspaceDir: workspace, result: storeResult });
      raw.calls.push({ operation: "readMemoryHostEventRecords", workspaceDir: workspace, result: eventRecords });
      publicResult = { ...publicResult, documents: await documents(workspace, Object.keys(input.files)), recall: storeResult, eventRecords };
      raw.physical = await physical(root);
      raw.fsTree = await tree(root);
      raw.files = await Promise.all((await allFiles(root)).map(async (filename) => ({ path: filename,
        bytes: (await fs.readFile(filename)).toString("hex") })));
    }
    return mapGetFixturePaths(publicResult, root);
  } finally {
    await fs.writeFile(path.join(runtimeConfig.evidenceDirectory, "native-raw.json"), JSON.stringify([raw]));
    mock.timers.reset();
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
  }
}

export async function observeBudget({operation,input}, {packageRoot,temporary,evidence}) {
  if ((operation === "memory-budget-runtime" ? "memory-budget" : operation === "memory-budget-apply-runtime"
      ? "memory-budget-apply" : null) !== input.kind) throw Error("Unexpected budget operation");
  const directory=await fs.mkdtemp(path.join(temporary,"budget-capture-"));
  const modules=new Set();
  const hook=registerHooks({load(url,context,next) {
    if (url.startsWith("file:")) {
      const file=fileURLToPath(url);
      if (file.startsWith(packageRoot+path.sep)) modules.add(path.relative(packageRoot,file));
    }
    return next(url,context);
  }});
  const diagnostic = evidence.diagnostic = {
    worker: { pid: process.pid, ppid: process.ppid, isMainThread,
      node: process.version, icu: process.versions.icu, unicode: process.versions.unicode },
  };
  try {
    const result=await runMemoryBudgetRuntime(input,{runtimeRoot:packageRoot,evidenceDirectory:directory,diagnostic});
    const [raw]=JSON.parse(await fs.readFile(path.join(directory,"native-raw.json"),"utf8"));
    const addons={};
    for (const item of process.report.getReport().sharedObjects) {
      if (!item.endsWith(".node")) continue;
      const name=await fs.realpath(item);
      const rel=path.relative(path.dirname(packageRoot),name);
      if (rel.startsWith("..")) throw Error("Native addon was outside the installed dependency tree");
      addons[rel]=createHash("sha256").update(await fs.readFile(name)).digest("hex");
    }
    diagnostic.raw = raw;
    diagnostic.addons = addons;
    return result;
  } finally {
    diagnostic.modules = [...modules].sort();
    hook.deregister();
  }
}
