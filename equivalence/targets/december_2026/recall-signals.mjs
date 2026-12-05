// Capture OpenClaw's real recording, source ingestion, event journal and origin worker.
import fs from "node:fs/promises";
import path from "node:path";
import os from "node:os";
import { createHash } from "node:crypto";
import { DatabaseSync } from "node:sqlite";
import { mock } from "node:test";
import { gzipSync } from "node:zlib";
import { bytes, database, failure, owned, tree, recallSourceWitnesses, returned, TRIGGER, TRIGGER_SQL }
  from "../../recall-signals-runtime.mjs";

const schemaSQL = "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name";

export async function observeRecallSignals(input, fromRelease, publicSdk, raw) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "december-recall-"));
  const fixture = path.join(root, "fixture"), workspace = path.join(fixture, "workspace");
  const stateDirectory = path.join(root, "state"), configPath = path.join(root, "openclaw.json");
  const env = { OPENCLAW_HOME: fixture, OPENCLAW_CONFIG_PATH: configPath, OPENCLAW_STATE_DIR: stateDirectory };
  const prior = Object.fromEntries(Object.keys(env).map(k => [k, process.env[k]]));
  const config = { agents: {defaults: {workspace}, list: [{id: "main", workspace}]},
    logging: {level: "silent", consoleLevel: "silent", file: path.join(fixture, "native.log")} };
  Object.assign(raw, { input, fixtureBase: fixture, workspace, stateDirectory, config, operations: [],
    calls: [], physical: [], chunks: {}, closed: false });
  async function physical(directory) {
    const files = {}, databases = {};
    for (const [relative, content] of Object.entries(await tree(directory))) {
      const chunks = [];
      for (let offset = 0; offset < content.length; offset += 65536) {
        const piece = content.subarray(offset, offset + 65536);
        const sha = createHash("sha256").update(piece).digest("hex");
        if (!Object.hasOwn(raw.chunks, sha)) raw.chunks[sha] = gzipSync(piece).toString("base64");
        chunks.push(sha);
      }
      files[relative] = {size: content.length, sha256: createHash("sha256").update(content).digest("hex"), chunks};
      if (content.subarray(0, 16).equals(Buffer.from("SQLite format 3\0"))) {
        databases[relative] = database(path.join(directory, relative));
      }
    }
    return {root: directory, files, databases};
  }
  async function capture() {
    const sample = { fixture: await physical(fixture), state: await physical(stateDirectory),
      config: bytes(await fs.readFile(configPath)) };
    const wire = Buffer.from(JSON.stringify(sample));
    raw.physical.push({ encoding: "gzip-json-base64", uncompressedBytes: wire.length,
      sha256: createHash("sha256").update(wire).digest("hex"), data: gzipSync(wire).toString("base64") });
  }
  async function call(owner, args) {
    const entry = {operation: owner.name, arguments: structuredClone(args)};
    raw.calls.push(entry);
    try { const result = await owner(...args); entry.returnValue = returned(result); return result; }
    catch (error) { entry.error = failure(error); throw error; }
  }
  let configOwner, agent, shared;
  try {
    Object.assign(process.env, env);
    await fs.mkdir(workspace, {recursive: true});
    await fs.writeFile(configPath, JSON.stringify(config));
    configOwner = await publicSdk("runtime-config-snapshot");
    configOwner.setRuntimeConfigSnapshot(config);
    const [dream, keyed, rank, store, origins, events, ingestion, schema, tombstones] = await Promise.all([
      fromRelease("dreaming-state-Cet9ZTRp.mjs"), publicSdk("plugin-state-store-runtime"),
      fromRelease("short-term-promotion-BjPaWHiV.mjs"), fromRelease("dreaming-dreams-file-BDSlVgsf.mjs"),
      fromRelease("memory-entry-origins-DvOuErFS.mjs"), fromRelease("memory-host-events-DMiIqc6B.mjs"),
      fromRelease("session-ingestion-CS2EPk_t.mjs"), fromRelease("memory-core-host-engine-storage-DX5qHPkl.mjs"),
      fromRelease("memory-session-tombstones-D-yrgJzp.mjs"),
    ]);
    const state = await fromRelease("openclaw-state-db-BE8ZFbVw.mjs");
    shared = state.openOpenClawStateDatabase({env}).path;
    agent = await fromRelease("openclaw-agent-db-iCS9rt4u.mjs");
    const handle = agent.openOpenClawAgentDatabase({agentId: "main", env});
    schema.n(handle.db);
    dream.f(options => keyed.createPluginStateKeyedStore("memory-core", {...options, env}));
    mock.timers.enable({apis: ["Date"], now: input.nowMs});
    for (const row of input.tombstones) tombstones.r(handle.db, {...row, createdAt: input.nowMs});
    await call(store.S, [workspace, structuredClone(input.store)]);
    for (const [relative, contents] of Object.entries(input.files)) {
      const target = owned(workspace, relative);
      await fs.mkdir(path.dirname(target), {recursive: true});
      await fs.writeFile(target, contents, {flag: "wx"});
    }
    const sources = items => recallSourceWitnesses(workspace, items, store.B);
    async function observe(nowMs) {
      // December exposes a membership query; retain all stored tombstone columns alongside it.
      const db = new DatabaseSync(handle.path, {readOnly: true});
      let rows;
      try {
        rows = db.prepare("SELECT session_id AS sessionId, agent_id AS agentId, reason, created_at AS createdAt "
          + "FROM memory_session_tombstones WHERE agent_id=? ORDER BY session_id").all("main");
      } finally { db.close(); }
      const ids = rows.map(row => row.sessionId);
      const found = await origins.t({agentId: "main", sessionIds: ids});
      if (found.size !== ids.length || ids.some(id => !found.has(id))) throw Error("Tombstone owner disagrees with SQLite");
      return { recall: await call(store.v, [workspace, new Date(nowMs).toISOString()]),
        origins: {main: await call(origins.n, [{agentId: "main"}])}, tombstones: {main: rows},
        events: await call(events.n, [{workspaceDir: workspace, env}]) };
    }
    raw.initialState = await observe(input.nowMs);
    await capture();
    const observations = [];
    for (const operation of input.operations) {
      mock.timers.setTime(operation.nowMs);
      const actual = {operation}, observed = {operation, completed: false};
      raw.operations.push(actual);
      let triggerDb;
      try {
        let results = operation.results ?? operation.items;
        if (operation.op === "append-grounded") {
          const args = {workspaceDir: workspace, ...operation.append};
          const relative = "memory/.dreams/session-corpus/" + args.day + ".txt";
          actual.producer = {owner: ingestion.r.name, arguments: args,
            sourcesBefore: await sources([{path: relative, startLine: 1, endLine: 1}])};
          results = await call(ingestion.r, [args]);
          actual.producer.returnValue = returned(results);
          actual.producer.sourcesAfter = await sources(results);
        }
        const args = {workspaceDir: workspace, nowMs: operation.nowMs, timezone: input.timezone,
          query: operation.query, results};
        for (const key of ["dedupeByQueryPerDay", "dayBucket", "signalType"]) {
          if (Object.hasOwn(operation, key)) args[key] = operation[key];
        }
        if (operation.op !== "recall") args.signalType = "grounded";
        actual.arguments = structuredClone(args);
        actual.sourcesBefore = await sources(results);
        if (operation.failOrigins) {
          triggerDb = new DatabaseSync(handle.path);
          triggerDb.exec(TRIGGER_SQL);
          actual.trigger = {name: TRIGGER, statement: TRIGGER_SQL, databasePath: handle.path,
            schemaBeforeDispatch: triggerDb.prepare(schemaSQL).all()};
        }
        try {
          actual.returnValue = returned(await call(rank.recordShortTermRecalls, [args]));
          observed.completed = true;
        } catch (error) { actual.error = failure(error); }
        observed.state = await observe(operation.nowMs);
        actual.observed = observed;
        actual.sourcesAfter = await sources(results);
        await capture();
      } finally {
        if (triggerDb) {
          try { triggerDb.exec("DROP TRIGGER " + TRIGGER); actual.trigger.afterDropSchema = triggerDb.prepare(schemaSQL).all(); }
          finally { triggerDb.close(); }
        }
      }
      observations.push(observed);
    }
    return {before: raw.initialState, observations};
  } finally {
    mock.timers.reset();
    try {
      await agent?.closeOpenClawAgentDatabasesAsync();
      if (shared) await (await fromRelease("openclaw-state-db-cache-D_h3WNAo.mjs")).l(shared);
      configOwner?.clearRuntimeConfigSnapshot();
      raw.closed = true;
    } finally {
      for (const [key, value] of Object.entries(prior)) {
        if (value === undefined) delete process.env[key]; else process.env[key] = value;
      }
      await fs.rm(root, {recursive: true, force: true});
    }
  }
}
