// Rank against dedicated, real SQLite plugin stores using only the release's
// writer, reader, keyed-store factory and candidate ranking owners.
import fs from "node:fs/promises";
import os from "node:os";
import { DatabaseSync } from "node:sqlite";
import path from "node:path";

function readDatabase(filename) {
  const db = new DatabaseSync(filename, {readOnly: true});
  try {
    db.exec("PRAGMA query_only=ON; BEGIN DEFERRED");
    const schema = db.prepare("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").all();
    const tables = {};
    for (const entry of schema.filter(row => row.type === "table")) {
      const quoted = '"' + entry.name.replaceAll('"', '""') + '"';
      tables[entry.name] = db.prepare(`SELECT * FROM ${quoted}`).all();
    }
    return { schema, tables };
  } finally {
    if (db.isTransaction) db.exec("ROLLBACK");
    db.close();
  }
}

export async function promotionRanking(input, fromRelease, publicSdk, evidence = {}) {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), "openclaw-dec3-promotion-"));
  const workspaceDir = path.join(directory, "workspace");
  const env = { OPENCLAW_STATE_DIR: path.join(directory, "state"), OPENCLAW_HOME: directory,
    OPENCLAW_CONFIG_PATH: path.join(directory, "config.json") };
  const previous = Object.fromEntries(Object.keys(env).map(k => [k, process.env[k]]));
  const handles = new Map();
  let filename, closeDatabase;
  let operation = "configure";
  try {
    Object.assign(process.env, env);
    await fs.mkdir(workspaceDir);
    await fs.writeFile(env.OPENCLAW_CONFIG_PATH, JSON.stringify({ agents: {defaults: {workspace: workspaceDir}} }));
    const [dream, store, ranking, plugin, paths, lifecycle, state] = await Promise.all([
      fromRelease("dreaming-state-Cet9ZTRp.mjs"),
      fromRelease("dreaming-dreams-file-BDSlVgsf.mjs"),
      fromRelease("short-term-promotion-BjPaWHiV.mjs"),
      publicSdk("plugin-state-store-runtime"),
      fromRelease("openclaw-state-db.paths-BuOhnKZC.mjs"),
      fromRelease("openclaw-state-db-cache-D_h3WNAo.mjs"),
      fromRelease("openclaw-state-db-BE8ZFbVw.mjs"),
    ]);
    filename = paths.resolveOpenClawStateSqlitePath(env);
    closeDatabase = lifecycle.l;
    if (closeDatabase.name !== "closeOpenClawStateDatabaseByPathAsync") throw Error("Unexpected state database lifecycle owner");
    // Host admission completes before the plugin worker sees its first store.
    // Rank has its own explicit nowMs; storage workers and the host share real time.
    operation = "open-state";
    const admitted = state.openOpenClawStateDatabase({ env });
    if (admitted.path !== filename) throw Error("Ranking opened another shared-state file");
    const { S: writeStore, x: writePhaseSignalStore, v: readStore, g: readPhaseSignalStore } = store;
    if (writeStore.name !== "writeStore" || writePhaseSignalStore.name !== "writePhaseSignalStore"
        || readStore.name !== "readStore" || readPhaseSignalStore.name !== "readPhaseSignalStore") {
      throw Error("The authenticated December release does not expose the declared promotion store owners");
    }
    dream.f(options => {
      const selected = plugin.createPluginStateKeyedStore("memory-core", {...options, env});
      handles.set(options.namespace, selected);
      return selected;
    });
    operation = "write-recall";
    await writeStore(workspaceDir, structuredClone(input.store));
    operation = "write-phase";
    await writePhaseSignalStore(workspaceDir, structuredClone(input.phase));
    const nowIso = new Date(input.nowMs).toISOString();
    async function read() {
      return { recall: await readStore(workspaceDir, nowIso),
        phase: await readPhaseSignalStore(workspaceDir, nowIso) };
    }
    operation = "read-before";
    const before = await read();
    evidence.sqliteBefore = readDatabase(filename);
    operation = "rank";
    const queries = [];
    for (const query of input.queries) {
      const request = { ...structuredClone(query.options), workspaceDir, nowMs: input.nowMs };
      queries.push({ label: query.label, candidates: await ranking.rankShortTermPromotionCandidates(request) });
    }
    operation = "read-after";
    const after = await read();
    evidence.sqliteAfter = readDatabase(filename);
    evidence.keyedNamespaces = {};
    for (const [namespace,handle] of handles) {
      evidence.keyedNamespaces[namespace] = (await handle.entries()).length;
    }
    return { before, queries, after };
  } catch (error) {
    evidence.failure = { operation, causes: [] };
    const seen = new Set();
    for (let cause = error; cause && typeof cause === "object" && !seen.has(cause); cause = cause.cause) {
      seen.add(cause);
      evidence.failure.causes.push({ name: cause.name, message: cause.message,
        code: cause.code, operation: cause.operation, stack: cause.stack });
    }
    throw error;
  } finally {
    try {
      // Drains registered worker resources, joins maintenance and retires this handle.
      if (filename && closeDatabase) await closeDatabase(filename);
    } finally {
      for (const [key, value] of Object.entries(previous)) {
        if (value === undefined) delete process.env[key]; else process.env[key] = value;
      }
      await fs.rm(directory, { recursive: true, force: true });
    }
  }
}
