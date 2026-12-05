// Real December release bindings for the common persisted publication fixture.
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { createHash } from "node:crypto";
import { fileRecord } from "./file-chunks.mjs";
import { runPromotionApplyFamily } from "../../promotion-apply-family-runtime.mjs";

const digest = data => createHash("sha256").update(data).digest("hex");

async function loadOwners(imp, env) {
  const state = await imp("dist/openclaw-state-db-BE8ZFbVw.mjs");
  const admitted = state.openOpenClawStateDatabase({env});
  const [dream, keyed, store, events, ranking, agent, lifecycle] = await Promise.all([
    imp("dist/dreaming-state-Cet9ZTRp.mjs"), imp("dist/plugin-sdk/plugin-state-store-runtime.js"),
    imp("dist/dreaming-dreams-file-BDSlVgsf.mjs"), imp("dist/memory-host-events-DMiIqc6B.mjs"),
    imp("dist/short-term-promotion-BjPaWHiV.mjs"), imp("dist/openclaw-agent-db-iCS9rt4u.mjs"),
    imp("dist/openclaw-state-db-cache-D_h3WNAo.mjs"),
  ]);
  return {
    configure: dream.f, createStore: keyed.createPluginStateKeyedStore,
    close: async () => { await agent.closeOpenClawAgentDatabasesAsync(); await lifecycle.l(admitted.path); },
    readRaw: store._, normalize: store.H, retain: store.A, read: store.v, write: store.S,
    events: events.n, databasePath: () => admitted.path, apply: ranking.applyShortTermPromotions,
    origins: async request => (await imp("dist/memory-entry-origins-DvOuErFS.mjs")).i(request),
    artifact: async request => (await imp("dist/memory-artifact-provenance-BzZ7PRzN.mjs")).a(request),
  };
}

export async function observeApplyFamily(definition, packageRoot, evidence, installed) {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), "december-promotion-"));
  const previous = process.env.FS_SAFE_NATIVE_MODE;
  process.env.FS_SAFE_NATIVE_MODE = "require";
  const chunks = {};
  try {
    const result = await runPromotionApplyFamily(definition,
      {runtimeRoot: packageRoot, evidenceDirectory: directory}, {
        loadOwners,
        runtimeIdentity: () => ({node: process.version, icu: process.versions.icu, unicode: process.versions.unicode}),
        encodeFile: data => fileRecord(data, chunks),
        record: raw => { evidence.diagnostic = raw; evidence.fileChunks = chunks; },
      });
    const dependencyRoot = path.dirname(await fs.realpath(packageRoot));
    const addon = path.join(dependencyRoot, "@openclaw/fs-safe-linux-x64-gnu/fs-safe-native.node");
    if (!process.report.getReport().sharedObjects.includes(addon)) throw Error("The pinned native fs-safe addon did not load");
    const name = path.relative(dependencyRoot, addon);
    const sha = digest(await fs.readFile(addon));
    if (installed.has(name) && installed.get(name) !== sha) throw Error("Mapped fs-safe binary changed");
    installed.set(name, sha);
    evidence.nativeAddon = {name, sha256: sha};
    return result;
  } finally {
    if (previous === undefined) delete process.env.FS_SAFE_NATIVE_MODE; else process.env.FS_SAFE_NATIVE_MODE = previous;
    await fs.rm(directory, {recursive: true, force: true});
  }
}
