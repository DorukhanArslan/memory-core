// Read the published SQLite store after the seeding process has exited.
import { mock } from "node:test";
import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [phase, directory, runtime, fixtureFile] = process.argv.slice(2);
const fixture = JSON.parse(await fs.readFile(fixtureFile, "utf8"));
const release = name => import(pathToFileURL(path.join(runtime, "dist", name)));
const source = name => import(pathToFileURL(path.resolve(name)));
const snapshot = await release("plugin-sdk/runtime-config-snapshot.js");
snapshot.setRuntimeConfigSnapshot({agents: {ownership: "explicit", entries: {main: {workspace: directory}}}});
const store = await release("plugin-sdk/session-store-runtime.js");
const accessor = await release("session-accessor-DSnv1O5M.mjs");
const { n: visible } = await release("transcript-visible-events-Dpm7lf-S.mjs");
const { t: context } = await release("session-Bg6UMMEP.mjs");
const storePath = store.resolveStorePath(undefined, {agentId: "main"});
const results = {};

async function overlapReaders(target) {
  const {withHistoryDatabase, closeIdleHistoryDatabaseScopes} = await source(
    "src/config/sessions/session-transcript-worker-scopes.ts");
  const {retainCachedOpenClawAgentDatabaseReadOnly} = await source(
    "src/state/openclaw-agent-db-readonly-scope.ts");
  const database = {path: accessor.resolveSessionTranscriptDatabasePath(target), agentId: target.agentId};
  const borrow = () => withHistoryDatabase(database, "comparison", () => {
    const held = retainCachedOpenClawAgentDatabaseReadOnly(database);
    if (!held.found) throw Error("Expected the persisted history database");
    return held;
  });
  const ids = handle => handle.database.db.prepare(
    "SELECT event_json FROM transcript_events WHERE session_id = ? ORDER BY seq"
  ).all(target.sessionId).map(row => JSON.parse(row.event_json).id);
  const {value: first} = await borrow();
  try {
    const {value: sibling} = await borrow();
    let peer;
    try { peer = ids(sibling); } finally { sibling.claim.release(); }
    closeIdleHistoryDatabaseScopes();
    first.claim.assertCurrent();
    return {peer, afterClose: ids(first)};
  } finally {
    first.claim.release();
    closeIdleHistoryDatabaseScopes();
  }
}

for (const [name, rows] of Object.entries(fixture.sessions)) {
  const target = {sessionId: name, sessionKey: "agent:main:" + name, agentId: "main", storePath};
  if (phase === "seed") {
    await store.upsertSessionEntry({...target, entry: {sessionId: name, updatedAt: fixture.now}});
    const events = [{type: "session", id: name, version: 4, timestamp: fixture.timestamp},
      ...rows.map(row => ({timestamp: fixture.timestamp, ...row}))];
    await accessor.withTranscriptWriteSequence(target, sequence => sequence.replaceEvents(events));
    continue;
  }
  const events = await store.loadTranscriptEvents(target);
  if (!events?.length) throw Error("Missing persisted transcript: " + name);
  const branch = visible(events);
  // Compare the full user-visible selection, including summary and retained messages.
  results[name] = {events, visible: branch.map(row => row.id), context: context(branch)};
  if (name === "history") results.overlappingReads = await overlapReaders(target);
  if (name === "compaction") {
    const {SessionManager} = await source("src/agents/sessions/session-manager.ts");
    const manager = await SessionManager.openBoundedAsync(target, {cwd: directory, maxBytes: 16384, maxEvents: 40});
    const {summary, firstKeptEntryId, tokensBefore} = fixture.nextCheckpoint;
    mock.timers.enable({apis: ["Date"], now: fixture.now});
    let id;
    try { id = await manager.appendCompactionAsync(summary, firstKeptEntryId, tokensBefore); }
    finally { mock.timers.reset(); }
    const saved = await store.loadTranscriptEvents(target);
    const entry = saved.find(row => row.id === id);
    if (!entry || saved.at(-1).id !== id) throw Error("New compaction checkpoint was not committed");
    results.compactionAppend = {checkpoint: {...entry, id: "<new-checkpoint>"}, context: context(visible(saved))};
  }
  if (name in fixture.admissions) {
    const input = fixture.admissions[name];
    const {SessionManager} = await source("src/agents/sessions/session-manager.ts");
    const {prepareEmbeddedAttemptSessionBoundary} = await source(
      "src/agents/embedded-agent-runner/run/attempt-session-prepare.ts");
    const manager = await SessionManager.openBoundedAsync(target, {cwd: directory, maxBytes: 16384, maxEvents: 40});
    const agent = {state: {messages: manager.buildSessionContext().messages}, convertToLlm: rows => rows};
    await prepareEmbeddedAttemptSessionBoundary({
      activeSession: {agent, subscribe: () => () => {}}, sessionManager: manager, isRawModelRun: false,
      attempt: {sessionId: name, prompt: input.content, inputProvenance: input.provenance},
      getUserTranscriptContexts: () => undefined, setActiveSessionSystemPrompt: () => {},
    });
    results[name + "Admission"] = manager.getBranch().filter(row => row.type === "message")
      .map(row => row.message.content);
  }
}
await fs.writeFile(path.join(directory, phase + ".json"), JSON.stringify(results));
