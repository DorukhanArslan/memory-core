// Exercise the release's flush admission, transcript accounting and durable retry ledger.
import fs from "node:fs";
import path from "node:path";
import { mock } from "node:test";
import { createHash } from "node:crypto";

const entryFields = ["totalTokens", "totalTokensFresh", "totalTokensVersion", "compactionCount", "memoryFlush", "incognito"];

function ownedEntry(entry) {
  if (entry == null) return null;
  return Object.fromEntries(entryFields.filter(key => Object.hasOwn(entry, key)).map(key => [key, entry[key]]));
}

function followupConfiguration(root, workspace, options, provider) {
  const model = {id: "fixture", name: "Fixture", contextWindow: options.contextWindowTokens, contextTokens: options.contextWindowTokens};
  return {
    agents: {ownership: "explicit", defaults: {
      workspace, userTimezone: "UTC",
      compaction: {memoryFlush: options.flushConfig ?? {}},
      ...(options.memoryFlushWritable === false ? {sandbox: {mode: "all", workspaceAccess: "ro"}} : {}),
    }, entries: {main: {workspace}}},
    models: {providers: {[provider]: {baseUrl: "http://127.0.0.1:1", models: [model]}}},
    plugins: {slots: {memory: "memory-core"}, allow: ["memory-core"], entries: {"memory-core": {enabled: true}}},
    logging: {level: "debug", consoleLevel: "silent", file: path.join(root, "native.log")},
  };
}

function digest(value) {
  return createHash("sha256").update(JSON.stringify(value)).digest("hex");
}

export async function observeFlushUsage(definition, {fromRelease, evidence}) {
  const {input} = definition;
  const nowMs = input.entry.updatedAt;
  const root = process.cwd();
  const workspace = path.join(root, "workspace");
  const state = path.join(root, "state");
  const configPath = path.join(root, "openclaw.json");
  const sentinel = path.join(workspace, "memory");
  fs.mkdirSync(workspace);
  fs.mkdirSync(state);
  fs.writeFileSync(sentinel, "Ordinary file occupying the configured daily-note directory.\n", {flag: "wx"});
  process.env.OPENCLAW_CONFIG_PATH = configPath;
  process.env.OPENCLAW_STATE_DIR = state;
  mock.timers.enable({apis: ["Date"], now: nowMs});
  let agentDatabases, stateDatabase, resetConfig, observer, capability, resolver;
  const trace = {caseId: definition.id, nowMs, pid: process.pid, steps: []};
  evidence.flushUsage = trace;
  try {
    const config = await fromRelease("plugin-sdk/runtime-config-snapshot.js");
    resetConfig = config.clearRuntimeConfigSnapshot;
    const setConfig = cfg => {
      fs.writeFileSync(configPath, JSON.stringify(cfg));
      config.setRuntimeConfigSnapshot(cfg);
    };
    const initial = followupConfiguration(root, workspace, input, input.isCli ? "codex-cli" : "anthropic");
    setConfig(initial);
    const {loadPluginMetadataSnapshot} = await fromRelease("plugin-metadata-snapshot-Dp8-kX5B.mjs");
    const {loadAndActivateRootPluginRegistry} = await fromRelease("loader-runtime-load-58WR6Xz8.mjs");
    const metadata = await loadPluginMetadataSnapshot({config: initial, workspaceDir: workspace});
    const registry = await loadAndActivateRootPluginRegistry({
      config: initial, workspaceDir: workspace, manifestRegistry: metadata.manifestRegistry,
      discovery: metadata.discovery, onlyPluginIds: ["memory-core"], cache: false, throwOnLoadError: true,
    });
    const registration = registry.memoryCapabilities.find(row => row.pluginId === "memory-core" && typeof row.capability.flushPlanResolver === "function");
    if (!registration) throw Error("The loaded memory-core plugin did not register its flush plan");
    capability = registration.capability;
    resolver = capability.flushPlanResolver;
    trace.registryOwner = registration.pluginId;
    trace.resolverSha256 = createHash("sha256").update(resolver.toString()).digest("hex");
    trace.cliBackendRegistered = [input, ...(input.steps ?? [])].some(step => step.isCli === true);
    if (trace.cliBackendRegistered) {
      registry.cliBackends.push({pluginId: "fixture-cli", source: "test",
        backend: {id: "codex-cli", config: {command: "fixture-cli-command-not-executed"}}});
    }
    let current;
    capability.flushPlanResolver = function(...args) {
      const plan = resolver.apply(this, args);
      current.plans.push({contextWindowTokens: args[0].contextWindowTokens, nowMs: args[0].nowMs, plan});
      return plan;
    };
    // Retain the actual target preparation and its actual rejection. The original Promise is returned.
    const originalMkdir = fs.promises.mkdir;
    observer = mock.method(fs.promises, "mkdir", function(directory, ...args) {
      const result = originalMkdir.call(this, directory, ...args);
      if (current && directory === sentinel) {
        const row = {directory, options: args[0]};
        current.directoryRequests.push(row);
        result.then(() => { row.succeeded = true; }, err => { row.error = {code: err.code, syscall: err.syscall, path: err.path}; });
      }
      return result;
    });
    const sessions = await fromRelease("session-accessor-BizF2kjr.mjs");
    const {m: readAccounting} = await fromRelease("session-transcript-readers-Dl-DYTb8.mjs");
    const {isIncognitoSessionKey} = await fromRelease("incognito-session-key-DQh8HUoS.mjs");
    const {runMemoryFlushIfNeeded} = await fromRelease("agent-runner-memory-rPcxRjkM.mjs");
    agentDatabases = await fromRelease("openclaw-agent-db-iCS9rt4u.mjs");
    stateDatabase = await fromRelease("openclaw-state-db-BE8ZFbVw.mjs");
    const {sessionKey} = input;
    let entry = structuredClone(input.entry);
    const scope = {agentId: "main", sessionKey, storePath: path.join(state, "agents/main/sessions/sessions.json")};
    const tx = {...scope, sessionId: entry.sessionId};
    const incognitoKey = isIncognitoSessionKey(sessionKey);
    const processOnly = entry.incognito === true || incognitoKey;
    Object.assign(trace, {processOnly, incognitoKey, scope});
    const {SessionManager} = await fromRelease("session-manager-ChdoqWyX.mjs");
    // The release owns the format header. Active transcript accounting measures the literal events.
    const replace = rows => sessions.withTranscriptWriteSequence(tx, writer =>
      writer.replaceEvents([trace.transcriptHeader, ...rows]));
    if (!processOnly) {
      await sessions.replaceSessionEntry(scope, entry);
      const manager = await SessionManager.openAsync(tx, workspace);
      trace.transcriptHeader = manager.getHeader();
      if (trace.transcriptHeader?.id !== tx.sessionId || trace.transcriptHeader.type !== "session") {
        throw Error("The new session manager returned no authoritative transcript header");
      }
      await replace(input.events);
    }
    const snapshots = [];
    for (const step of input.steps ?? [{}]) {
      const options = {...input, ...step};
      const provider = options.isCli ? "codex-cli" : "anthropic";
      const cfg = followupConfiguration(root, workspace, options, provider);
      setConfig(cfg);
      if (step.entryPatch) {
        entry = {...entry, ...structuredClone(step.entryPatch)};
        if (!processOnly) await sessions.replaceSessionEntry(scope, entry);
      }
      if (Object.hasOwn(step, "events") && !processOnly) await replace(step.events);
      current = {before: structuredClone(entry), provider, phases: [], plans: [], directoryRequests: [], visibleErrors: []};
      trace.steps.push(current);
      const sessionStore = {[sessionKey]: entry};
      const followupRun = {
        prompt: options.promptForEstimate, enqueuedAt: nowMs, summaryLine: "",
        run: {agentId: "main", agentDir: path.join(root, "agent"), sessionId: tx.sessionId, sessionKey,
          sessionFile: sessionKey, workspaceDir: workspace, config: cfg,
          skillsSnapshot: {prompt: "", skills: []}, provider, model: "fixture",
          thinkingCatalog: [{provider, id: "fixture", input: ["text"]}], thinkLevel: "off", verboseLevel: "off",
          elevatedLevel: "off", bashElevated: {enabled: false, allowed: false, defaultLevel: "off"},
          timeoutMs: 1000, blockReplyBreak: "message_end", skipProviderRuntimeHints: true},
      };
      const {signal} = new AbortController();
      const result = await runMemoryFlushIfNeeded({cfg, followupRun, promptForEstimate: options.promptForEstimate,
        defaultModel: "fixture", resolvedVerboseLevel: "off", sessionEntry: entry, sessionStore, sessionKey,
        storePath: scope.storePath, isHeartbeat: options.isHeartbeat ?? false, abortSignal: signal,
        replyOperation: {abortSignal: signal, setPhase(phase) { current.phases.push(phase); }},
        onVisibleErrorPayloads(payloads) { current.visibleErrors.push(...payloads); },
      });
      current.result = structuredClone(result);
      current.sessionStoreEntry = structuredClone(sessionStore[sessionKey]);
      entry = result.sessionEntry;
      if (!processOnly) {
        await agentDatabases.closeOpenClawAgentDatabasesAsync();
        await stateDatabase.closeOpenClawStateDatabaseAsync();
        current.closedBeforeRead = true;
        current.persistedEntry = await sessions.loadSessionEntry(scope);
        const events = await sessions.loadTranscriptEvents(tx);
        current.reopenedEvents = {count: events.length, sha256: digest(events), events};
        current.accounting = await readAccounting(tx, {includeByteSize: true, includeUsage: true});
      } else {
        current.persistedEntry = null;
        current.accounting = null;
      }
      const attempts = current.directoryRequests.filter(x => x.error?.code === "EEXIST").length;
      if (current.phases.includes("memory_flushing") !== (attempts > 0)) {
        throw Error("The observed flush admission and actual target preparation disagree for " + definition.id);
      }
      snapshots.push({outcome: result.outcome, triggered: attempts > 0,
        entry: ownedEntry(entry), persistedEntry: ownedEntry(current.persistedEntry),
        transcriptByteSize: current.accounting?.byteSize ?? null, preparationAttempts: attempts});
    }
    return {provider: "none", snapshots};
  } finally {
    observer?.mock.restore();
    if (capability && resolver) capability.flushPlanResolver = resolver;
    if (agentDatabases) await agentDatabases.closeOpenClawAgentDatabasesAsync();
    if (stateDatabase) await stateDatabase.closeOpenClawStateDatabaseAsync();
    resetConfig?.();
    mock.timers.reset();
  }
}
