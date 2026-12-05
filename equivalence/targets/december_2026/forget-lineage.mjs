import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import {DatabaseSync} from "node:sqlite";
import {runForgetLineageRuntime} from "../../forget-lineage-runtime.mjs";

// The three preview/commit histories and the separate frozen two-session admission boundary.
const CASES = new Set(["forget-lineage-direct", "forget-lineage-promoted-mixed", "forget-lineage-missing-origin",
  "forget-boundaries-session-replay"]);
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

async function admissionOwners({imp, methods, owner, call, cfg}) {
  const corpusPath = "dist/plugin-sdk/memory-core-host-engine-sessions.js";
  const ingestionPath = "dist/session-ingestion-CS2EPk_t.mjs";
  const corpus = await imp(corpusPath), ingestion = await imp(ingestionPath);
  const list = await owner(corpusPath, "listSessionTranscriptCorpusEntriesForAgent",
    "listSessionTranscriptCorpusEntriesForAgent", corpus.listSessionTranscriptCorpusEntriesForAgent);
  const build = await owner(ingestionPath, "f", "sessionIngestionSourceFromCorpus", ingestion.f);
  const exclude = await owner(ingestionPath, "d", "sessionExclusionReasons", ingestion.d);
  const policy = await owner(ingestionPath, "s", "resolveAdmissionPolicy", ingestion.s);
  return async function observeAdmission(operation) {
    const decisions = [], batches = [];
    for (const agentId of operation.agentIds) {
      const purposes = [];
      for (const purpose of ["dreaming", "backfill"]) {
        // The sweep requests inexpensive active metadata. Backfill uses complete revisions.
        const listingOptions = purpose === "dreaming"
          ? {config: cfg, includeRetainedSqlite: true, includeContentRevision: false}
          : {includeRetainedSqlite: true};
        const entries = await call("listSessionTranscriptCorpusEntriesForAgent", list, [agentId, listingOptions]);
        const lookup = {agentId, sessionIds: entries.map(entry => entry.sessionId)};
        const forgotten = await methods.findForgottenMemorySessionIds(lookup);
        assert(forgotten instanceof Set);
        const admissionPolicy = policy(cfg.plugins?.entries?.["memory-core"]?.config);
        const sources = entries.map(entry => build(entry, purpose));
        if (sources.some(source => !source)) throw Error("A literal interactive source was not admitted for " + purpose);
        const reasons = await exclude(sources, admissionPolicy, forgotten);
        assert(reasons instanceof Map);
        const projected = sources.map(source => ({agentId, sessionId: source.sessionOrigin.sessionId,
          reason: reasons.get(source) ?? null}));
        const reasonReturns = sources.map(source => {
          const value = reasons.get(source);
          return value === undefined ? {type: "undefined"} : {type: typeof value, value};
        });
        purposes.push({purpose, listingOptions, entries, lookup, forgottenIds: [...forgotten],
          policy: admissionPolicy === undefined ? {type: "undefined"} : {type: "object", value: admissionPolicy},
          sources, reasonReturns, exclusions: [...reasons].map(([source, reason]) => ({
          sourceIndex: sources.indexOf(source), reason,
        })), projected});
      }
      assert.deepEqual(purposes[0].projected, purposes[1].projected);
      decisions.push(...purposes[0].projected);
      batches.push({agentId, purposes});
    }
    return {decisions, batches};
  };
}

async function decemberBindings({imp, cfg, raw, call, owner}, boundary) {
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
    methods, readTombstones, config,
    ...(boundary ? {observeAdmission: await admissionOwners({imp, methods, owner, call, cfg})} : {}),
    sessions: await imp("dist/plugin-sdk/session-store-runtime.js"),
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
      configPath: path.join(home, "openclaw.json"), evidenceDirectory: home,
      decemberBindings: context => decemberBindings(context, definition.operation === "forget-boundaries-runtime")});
  } finally {
    const raw = await fs.readFile(path.join(home, "native-raw.json"), "utf8").catch(error => {
      if (error.code !== "ENOENT") throw error;
    });
    if (raw) [evidence.diagnostic] = JSON.parse(raw);
  }
}
