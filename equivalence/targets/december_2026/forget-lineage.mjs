import fs from "node:fs/promises";
import path from "node:path";
import {DatabaseSync} from "node:sqlite";
import {runForgetLineageRuntime} from "../../forget-lineage-runtime.mjs";

// Only the three original preview / commit / repeat histories use this transport.
const CASES = new Set(["forget-lineage-direct", "forget-lineage-promoted-mixed", "forget-lineage-missing-origin"]);
const OWNERS = {
  "cli.runtime-sOzrpuT0.mjs": {runMemoryForget: "runMemoryForget"},
  "runtime-DIcLIHcp.mjs": {"defaultRuntime.writeJson": "r.writeJson"},
  "plugin-sdk/session-store-runtime.js": {upsertSessionEntry: "upsertSessionEntry"},
  "session-accessor-BizF2kjr.mjs": {
    withTranscriptWriteSequence: "withTranscriptWriteSequence", loadTranscriptEventsSync: "loadTranscriptEventsSync",
    recordSessionParticipant: "recordSessionParticipant",
  },
  "memory-entry-origins-DvOuErFS.mjs": {
    recordMemoryEntryOrigins: "i", listMemoryEntryOrigins: "n", findForgottenMemorySessionIds: "t",
  },
  "dreaming-dreams-file-BDSlVgsf.mjs": {readStore: "v", readPhaseSignalStore: "g"},
  "session-ingestion-CS2EPk_t.mjs": {readSessionIngestionState: "b"},
  "short-term-promotion-CaW2XC84.mjs": {readMemoryPreimages: "s"},
  "plugin-sdk/sqlite-runtime.js": {resolveOpenClawAgentSqlitePath: "resolveOpenClawAgentSqlitePath"},
};

async function decemberBindings({imp, cfg, raw, call, owner}) {
  const validation = (await imp("dist/validation-core-CrjDHzrW.mjs")).validateConfigObjectRaw(cfg);
  if (!validation.ok) throw Error(JSON.stringify(validation.issues));
  const config = await imp("dist/plugin-sdk/runtime-config-snapshot.js");
  await call("setRuntimeConfigSnapshot", config.setRuntimeConfigSnapshot, [cfg]);
  const {f: configure} = await imp("dist/dreaming-state-Cet9ZTRp.mjs");
  const keyed = await imp("dist/plugin-sdk/plugin-state-store-runtime.js");
  configure(options => keyed.createPluginStateKeyedStore("memory-core", options));
  const methods = {};
  for (const [relative, exports] of Object.entries(OWNERS)) {
    const name = "dist/" + relative, mod = await imp(name);
    for (const [operation, exported] of Object.entries(exports)) {
      const fn = exported.split(".").reduce((value, key) => value[key], mod);
      methods[operation] = await owner(name, exported, operation, fn);
    }
  }
  raw.tombstoneReads = [];
  async function readTombstones({agentId}) {
    const databasePath = methods.resolveOpenClawAgentSqlitePath({agentId, env: process.env});
    const db = new DatabaseSync(databasePath, {readOnly: true});
    let rows, candidateSessionIds, transaction;
    try {
      db.exec("BEGIN DEFERRED");
      rows = db.prepare("SELECT * FROM memory_session_tombstones WHERE agent_id = ? ORDER BY session_id").all(agentId);
      candidateSessionIds = db.prepare(
        "SELECT session_id FROM transcript_events UNION SELECT session_id FROM memory_session_tombstones ORDER BY session_id",
      ).all().map(row => row.session_id);
      transaction = {mode: "deferred", active: db.isTransaction};
    } finally {
      if (db.isTransaction) db.exec("ROLLBACK");
      db.close();
    }
    const found = await methods.findForgottenMemorySessionIds({agentId, sessionIds: candidateSessionIds});
    if (!(found instanceof Set) || found.size !== rows.length || rows.some(row => !found.has(row.session_id))) {
      throw Error("Released forgotten-session lookup disagrees with its own durable tombstones");
    }
    raw.tombstoneReads.push({agentId, databasePath, transaction, rows, candidateSessionIds, foundSessionIds: [...found]});
    return rows.map(row => ({
      sessionId: row.session_id, agentId: row.agent_id, reason: row.reason, createdAt: row.created_at,
    }));
  }
  return {
    methods, readTombstones, config, sessions: await imp("dist/plugin-sdk/session-store-runtime.js"),
    runtimeIO: (await imp("dist/runtime-DIcLIHcp.mjs")).r,
    closeAgents: (await imp("dist/openclaw-agent-db-lifecycle-CsVRt4ls.mjs")).s,
    closeState: (await imp("dist/openclaw-state-db-cache-D_h3WNAo.mjs")).s,
  };
}

export async function observeForgetLineage(definition, {packageRoot, evidence}) {
  if (!CASES.has(definition.id)) throw Error("Expected an original forget outcome fixture");
  const home = process.cwd(), stateDirectory = path.join(home, "state");
  try {
    return await runForgetLineageRuntime(definition.input, {runtimeRoot: packageRoot, stateDirectory,
      configPath: path.join(home, "openclaw.json"), evidenceDirectory: home, decemberBindings});
  } finally {
    const raw = await fs.readFile(path.join(home, "native-raw.json"), "utf8").catch(error => {
      if (error.code !== "ENOENT") throw error;
    });
    if (raw) [evidence.diagnostic] = JSON.parse(raw);
  }
}
