// Observe the released preparer and its owning publication worker over the registered local provider.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { mock } from "node:test";
import { logical } from "../../entry-provenance-runtime.mjs";
import { fileRecord } from "./file-chunks.mjs";

function readIndex(database, decode) {
  const db = new DatabaseSync(database, {readOnly: true});
  try {
    db.exec("BEGIN");
    return logical(db, decode);
  } finally {
    db.close();
  }
}

export async function observeEntryProvider(input, {fromRelease, importReference, evidence}) {
  if (input.kind !== "prepared-provider" || input.path !== "MEMORY.md") throw Error("Expected the registered provider fixture");
  const root = await fs.mkdtemp(path.join(process.cwd(), "native-entry-provider-"));
  const workspace = path.join(root, "workspace");
  const state = path.join(root, "state");
  const agentDir = path.join(state, "agents", "main", "agent");
  const filename = path.join(workspace, input.path);
  const env = {OPENCLAW_STATE_DIR: state, OPENCLAW_HOME: root, OPENCLAW_CONFIG_PATH: path.join(root, "openclaw.json")};
  const previous = Object.fromEntries(Object.keys(env).map(key => [key, process.env[key]]));
  const cfg = {
    agents: {ownership: "explicit", defaults: {workspace, systemAgent: {agentId: "main"}}, entries: {main: {workspace, agentDir}}},
    logging: {level: "silent", consoleLevel: "silent", file: path.join(root, "native.log")},
    session: {maintenance: {mode: "warn"}},
    memory: {search: {enabled: true, provider: "none", fallback: "none", sources: ["memory"],
      rememberAcrossConversations: true, experimental: {sessionMemory: true}, store: {vector: {enabled: false}}}},
  };
  const raw = {pid: process.pid, workspace, input, config: cfg, providerCalls: [], preparationChecks: [], databaseFiles: {}};
  evidence.diagnostic = raw;
  evidence.fileChunks = {};
  let manager, releaseManagers, config, closeAgents, closeState, decode;
  try {
    Object.assign(process.env, env);
    mock.timers.enable({apis: ["Date"], now: input.nowMs});
    await fs.mkdir(agentDir, {recursive: true});
    await fs.mkdir(workspace);
    await fs.writeFile(env.OPENCLAW_CONFIG_PATH, JSON.stringify(cfg));
    await fs.writeFile(filename, input.content);
    await fs.utimes(filename, input.mtimeMs / 1000, input.mtimeMs / 1000);

    const {r: build} = await fromRelease("read-file-CgdbfTNv.mjs");
    const {t: classify} = await fromRelease("memory-path-provenance-a4W_emye.mjs");
    const {r: prepare} = await fromRelease("manager-session-index-preparation-BwP_QHm6.mjs");
    const {embedMemoryDocuments} = await importReference("extensions/memory-core/src/memory/manager-embedding-policy.ts");
    const entry = await build(filename, workspace);
    const pathClassification = await classify({workspaceDir: workspace, absolutePath: filename, source: "memory"});
    raw.request = {entry, source: "memory", content: await fs.readFile(filename, "utf8"), pathClassification,
      chunking: input.chunking, hardMaxInputTokens: input.hardMaxInputTokens, provider: input.provider};
    raw.prepared = prepare(raw.request);
    const {chunks, contentHash} = raw.prepared;
    const provider = {...input.provider, async embedBatch(inputs, options) {
      const result = inputs.map(() => structuredClone(input.embeddingVector));
      raw.providerCalls.push({inputs, options, result});
      return result;
    }};
    const embeddings = await embedMemoryDocuments(provider, chunks.map(chunk => chunk.text), undefined, {});

    config = await fromRelease("plugin-sdk/runtime-config-snapshot.js");
    config.setRuntimeConfigSnapshot(cfg);
    const {f: configure} = await fromRelease("dreaming-state-Cet9ZTRp.mjs");
    const {createPluginStateKeyedStore} = await fromRelease("plugin-sdk/plugin-state-store-runtime.js");
    configure(options => createPluginStateKeyedStore("memory-core", options));
    const runtime = await fromRelease("extensions/memory-core/manager-runtime.js");
    releaseManagers = runtime.closeAllMemoryIndexManagers;
    ({closeOpenClawAgentDatabasesAsync: closeAgents} = await fromRelease("openclaw-agent-db-lifecycle-CzyzGzzW.mjs"));
    ({closeOpenClawStateDatabaseAsync: closeState} = await fromRelease("openclaw-state-db-BE8ZFbVw.mjs"));
    ({t: decode} = await fromRelease("embedding-vector-Nn3j1kf3.mjs"));
    manager = await runtime.MemoryIndexManager.get({cfg, agentId: "main", purpose: "cli"});
    raw.database = manager.settings.store.databasePath;
    raw.managerStatus = manager.status();
    raw.header = {entry: {path: entry.path, hash: contentHash, mtimeMs: entry.mtimeMs, size: entry.size},
      source: "memory", model: input.provider.model, now: Date.now(), vectorReady: false};
    const owner = manager.database;
    raw.published = await owner.replaceSource({...raw.header, chunks, embeddings}, () => {
      if (!owner.isOpen || owner !== manager.database) throw Error("Memory publication owner changed");
    }, async () => {
      const current = await build(filename, workspace);
      raw.preparationChecks.push(current);
      return current?.hash === entry.hash;
    });
    assert.equal(raw.published, true);
    raw.liveState = readIndex(raw.database, decode);
  } finally {
    try {
      await manager?.close();
      await releaseManagers?.();
      await closeAgents?.();
      await closeState?.();
      config?.clearRuntimeConfigSnapshot();
    } finally {
      mock.timers.reset();
      for (const [key, value] of Object.entries(previous)) {
        if (value === undefined) delete process.env[key];
        else process.env[key] = value;
      }
    }
  }

  const stateAfterClose = readIndex(raw.database, decode);
  assert.deepStrictEqual(stateAfterClose, raw.liveState);
  for (const suffix of ["", "-wal"]) {
    try {
      raw.databaseFiles[suffix] = fileRecord(await fs.readFile(raw.database + suffix), evidence.fileChunks);
    } catch (error) {
      if (suffix !== "-wal" || error.code !== "ENOENT") throw error;
    }
  }
  const fragments = raw.prepared.chunks.map(chunk => {
    const {startLine, endLine, text, hash} = chunk;
    const row = stateAfterClose.chunks.find(row => row.startLine === startLine && row.endLine === endLine &&
      row.text === text && row.hash === hash);
    if (!row) throw Error("Prepared entry fragment missing from the reopened index");
    return {id: row.id, startLine, endLine, ...(chunk.entryStartLine === undefined ? {} :
      {entryStartLine: chunk.entryStartLine, entryEndLine: chunk.entryEndLine}),
      text, hash, provenance: row.provenance, recall: row.recall};
  });
  return {provider: "none", contentHash: raw.prepared.contentHash, fragments, state: stateAfterClose};
}
