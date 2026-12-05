// Bind the unchanged durable requests to the December plugin, transcript and index owners.
import assert from "node:assert/strict";

export async function decemberDurableOwners(imp, cfg, workspace) {
  const load = name => imp("dist/" + name);
  const config = await load("plugin-sdk/runtime-config-snapshot.js");
  config.setRuntimeConfigSnapshot(cfg);
  const sessions = await load("plugin-sdk/session-store-runtime.js");
  const accessor = await load("session-accessor-BizF2kjr.mjs");
  const {isIncognitoSessionKey} = await load("incognito-session-key-DQh8HUoS.mjs");
  const {n: visibleEvents} = await load("transcript-visible-events-Dpm7lf-S.mjs");
  const {t: buildContext} = await load("session-Bg6UMMEP.mjs");
  const {t: toModelMessages} = await load("messages-6waUx54i.mjs");
  const engine = await load("plugin-sdk/memory-core-host-engine-sessions.js");
  const host = await load("plugin-sdk/memory-host-search.js");
  const runtime = await load("extensions/memory-core/manager-runtime.js");

  async function writeSeed(target, entry, events) {
    if (events !== undefined && isIncognitoSessionKey(target.sessionKey)) {
      const result = await accessor.createSessionEntryWithTranscript(target,
        () => ({ok: true, entry, transcriptEvents: events}), {cwd: workspace});
      if (!result.ok) throw Error("The original private session creation failed");
      return result;
    }
    const result = await sessions.upsertSessionEntry({...target, entry});
    if (events !== undefined) {
      await accessor.withTranscriptWriteSequence(target, async sequence => {
        assert.deepEqual(await sequence.readEvents(), []);
        await sequence.replaceEvents(events);
      });
      assert.deepEqual(await sessions.loadTranscriptEvents(target), events);
    }
    return result;
  }

  async function openManager(agentId) {
    const {loadPluginMetadataSnapshot} = await load("plugin-metadata-snapshot-Dp8-kX5B.mjs");
    const {loadAndActivateRootPluginRegistry} = await load("loader-runtime-load-58WR6Xz8.mjs");
    const metadata = loadPluginMetadataSnapshot({config: cfg, workspaceDir: workspace});
    const registry = await loadAndActivateRootPluginRegistry({config: cfg, workspaceDir: workspace,
      onlyPluginIds: ["memory-core"], manifestRegistry: metadata.manifestRegistry,
      discovery: metadata.discovery, activate: true});
    if (!registry.tools.some(t => t.pluginId === "memory-core" && t.names.includes("memory_search"))) {
      throw Error("The released memory-core plugin did not register its search tool");
    }
    const {manager, error} = await host.getActiveMemorySearchManager({cfg, agentId});
    if (!manager) throw Error(error ?? "The registered memory search manager was unavailable");
    return manager;
  }

  async function resetCutoff(entry, source) {
    const cutoff = await engine.readSessionResetRecallCutoff(source);
    assert.deepEqual(cutoff,
      Object.getOwnPropertyDescriptor(entry, Symbol.for("openclaw.memory.sessionResetRecallCutoff"))?.value);
    return cutoff;
  }

  async function close() {
    try {
      await host.closeActiveMemorySearchManagers(cfg);
      await runtime.closeAllMemoryIndexManagers();
    } finally {
      try {
        await (await load("openclaw-agent-db-lifecycle-CzyzGzzW.mjs")).closeOpenClawAgentDatabasesAsync();
        await (await load("openclaw-state-db-cache-BpHCmKB5.mjs")).closeOpenClawStateDatabaseAsync();
      } finally { config.clearRuntimeConfigSnapshot(); }
    }
  }

  return {sessions, accessor, engine, visibleEvents, buildContext, toModelMessages,
    writeSeed, openManager, resetCutoff, close,
    readTranscript: scope => sessions.loadTranscriptEvents(scope),
    readEntry: scope => sessions.getSessionEntryAsync(scope)};
}
