// Real registered memory plugin, CLI index owner and durable transcript writer.
import fs from "node:fs/promises";
import path from "node:path";
import { backup, DatabaseSync } from "node:sqlite";
import { mock } from "node:test";
import { logical } from "../../entry-provenance-runtime.mjs";
import { mapGetFixturePaths } from "../../get-contract-runtime.mjs";
import { fileRecord } from "./file-chunks.mjs";

export async function observeEntryMemory(input, {fromRelease, evidence}) {
  const session = input.kind === "session-projection";
  if (!session && input.kind !== "published-memory") throw Error("Expected a memory/session publication fixture");
  const base = process.cwd(), workspace = path.join(base, "workspace"), state = path.join(base, "state");
  const configPath = path.join(base, "openclaw.json"), clock = process.env.DEC3_ENTRY_CLOCK;
  const database = path.join(state, "agents/main/agent/openclaw-agent.sqlite");
  const cfg = {
    agents: {ownership: "explicit", entries: {main: {workspace}}, defaults: {workspace}},
    logging: {level: "silent", consoleLevel: "silent", file: path.join(base, "native.log")},
    session: {maintenance: {mode: "warn"}},
    memory: {search: {enabled: true, provider: "none", fallback: "none", sources: session ? ["sessions"] : ["memory"],
      rememberAcrossConversations: true, experimental: {sessionMemory: true}, store: {vector: {enabled: false}}}},
  };
  const raw = {input, kind: input.kind, fixtureBase: base, config: cfg, pid: process.pid, calls: [],
    snapshots: [], preparations: [], providerCalls: []};
  evidence.diagnostic = raw;
  evidence.fileChunks = {};
  evidence.images = [];
  const sdk = name => fromRelease("plugin-sdk/" + name + ".js");
  const returned = value => value === undefined ? {returnedUndefined: true} : {result: value};
  const prior = Object.fromEntries(["OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH", "OPENCLAW_HOME"]
    .map(key => [key, process.env[key]]));
  let config, runtime, host, manager;

  async function write(files) {
    for (const [relative, content] of Object.entries(files ?? {})) {
      if (path.isAbsolute(relative) || relative.split(/[\\/]/).includes("..")) throw Error("Source escaped workspace");
      const file = path.join(workspace, relative);
      await fs.mkdir(path.dirname(file), {recursive: true});
      await fs.writeFile(file, content);
      await fs.utimes(file, input.mtimeMs / 1000, input.mtimeMs / 1000);
      raw.calls.push({operation: "write", relative, content, mtimeMs: input.mtimeMs});
    }
  }
  async function readIndex(label, decode) {
    const db = new DatabaseSync(database, {readOnly: true}), image = path.join(base, "index-backup.sqlite");
    try {
      db.exec("BEGIN");
      const state = logical(db, decode);
      const transaction = {mode: "deferred", active: db.isTransaction};
      db.exec("ROLLBACK");
      await backup(db, image);
      evidence.images.push({label, transaction, image: fileRecord(await fs.readFile(image), evidence.fileChunks)});
      await fs.unlink(image);
      return state;
    } finally {
      db.close();
    }
  }
  try {
    Object.assign(process.env, {OPENCLAW_STATE_DIR: state, OPENCLAW_CONFIG_PATH: configPath, OPENCLAW_HOME: base});
    await fs.mkdir(workspace);
    await fs.writeFile(configPath, JSON.stringify(cfg));
    mock.timers.enable({apis: ["Date"], now: input.steps[0].nowMs});
    const validation = (await fromRelease("validation-core-CrjDHzrW.mjs")).validateConfigObjectRaw(cfg);
    if (!validation.ok) throw Error(JSON.stringify(validation.issues));
    config = await sdk("runtime-config-snapshot");
    config.setRuntimeConfigSnapshot(cfg);
    const metadata = (await fromRelease("plugin-metadata-snapshot-Dp8-kX5B.mjs"))
      .loadPluginMetadataSnapshot({config: cfg, workspaceDir: workspace});
    const registry = await (await fromRelease("loader-runtime-load-58WR6Xz8.mjs")).loadAndActivateRootPluginRegistry({
      config: cfg, workspaceDir: workspace, onlyPluginIds: ["memory-core"],
      manifestRegistry: metadata.manifestRegistry, activate: true,
    });
    evidence.plugins = registry.plugins.map(({id, status}) => ({id, status}));
    host = await sdk("memory-host-search");
    const active = await host.getActiveMemorySearchManager({cfg, agentId: "main"});
    if (!active.manager) throw Error(active.error);
    const sessions = await sdk("session-store-runtime");
    const accessor = await fromRelease("session-accessor-BizF2kjr.mjs");
    const scope = (item = {}) => ({agentId: "main", storePath: sessions.resolveStorePath(undefined, {agentId: "main"}),
      sessionKey: item.sessionKey ?? input.sessionKey, sessionId: item.entry?.sessionId ?? input.sessionId});
    async function replace(target, events) {
      const result = await accessor.withTranscriptWriteSequence(target, sequence => sequence.replaceEvents(events));
      raw.calls.push({operation: "withTranscriptWriteSequence.replaceEvents", target, events, ...returned(result)});
    }
    for (const item of input.sessions ?? []) {
      const target = scope(item), result = await sessions.upsertSessionEntry({...target, entry: item.entry});
      raw.calls.push({operation: "upsertSessionEntry", target, entry: item.entry, ...returned(result)});
      await replace(target, item.events);
    }
    await write(input.files);
    runtime = await fromRelease("extensions/memory-core/manager-runtime.js");
    manager = await runtime.MemoryIndexManager.get({cfg, agentId: "main", purpose: "cli"});
    if (!manager) throw Error("Released CLI memory manager unavailable");
    raw.calls.push({operation: "get", cfg, agentId: "main", purpose: "cli", status: manager.status()});
    const storage = await sdk("memory-core-host-engine-storage"), engine = await sdk("memory-core-host-engine-sessions");
    const {n: readCutoff} = await fromRelease("session-reset-recall-metadata-Dhgyf4jE.mjs");
    for (const step of input.steps) {
      await fs.writeFile(clock + ".next", String(step.nowMs));
      await fs.rename(clock + ".next", clock);
      mock.timers.setTime(step.nowMs);
      await write(step.write);
      if (step.events) await replace(scope(), step.events);
      manager.markMemoryWatchDirty();
      raw.calls.push({operation: "markMemoryWatchDirty", label: step.label});
      const request = {reason: "entry-provenance-fixture", force: step.force ?? false,
        ...(step.syncSessions ? {sessions: step.syncSessions} : {})};
      const result = await manager.sync(request);
      raw.calls.push({operation: "sync", label: step.label, request, ...returned(result)});
      const sources = [];
      if (session) {
        for (const source of await manager.listSessionCorpusEntries()) {
          const options = manager.buildSessionEntryOptions(source);
          const entry = await engine.buildSessionEntry(source.sessionFile, options);
          const projection = {source, entry, resetRecallCutoff: readCutoff(entry)};
          sources.push(projection);
          raw.calls.push({operation: "buildSessionEntry", options, ...projection});
        }
      }
      raw.snapshots.push({label: step.label, state: await readIndex(step.label, storage.decodeMemoryEmbedding), sources});
    }
    return mapGetFixturePaths({provider: "none", steps: raw.snapshots}, base);
  } finally {
    try {
      await manager?.close();
      raw.calls.push({operation: "close", completed: true});
      await runtime?.closeAllMemoryIndexManagers();
      await host?.closeActiveMemorySearchManagers(cfg);
      config?.clearRuntimeConfigSnapshot();
    } finally {
      mock.timers.reset();
      for (const [key, value] of Object.entries(prior)) {
        if (value === undefined) delete process.env[key];
        else process.env[key] = value;
      }
    }
  }
}
