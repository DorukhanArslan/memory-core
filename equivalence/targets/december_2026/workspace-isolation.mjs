// December resolves memory through its registered memory-core plugin and active host.
export async function loadWorkspaceOwners(imp, cfg, directory) {
  const { openOpenClawStateDatabase } = await imp("dist/openclaw-state-db-BE8ZFbVw.mjs");
  openOpenClawStateDatabase({ env: process.env });
  const { loadPluginMetadataSnapshot } = await imp("dist/plugin-metadata-snapshot-Dp8-kX5B.mjs");
  const { loadAndActivateRootPluginRegistry } = await imp("dist/loader-runtime-load-58WR6Xz8.mjs");
  const metadata = await loadPluginMetadataSnapshot({ config: cfg, workspaceDir: directory });
  const registry = await loadAndActivateRootPluginRegistry({
    config: cfg, workspaceDir: directory, onlyPluginIds: ["memory-core"],
    manifestRegistry: metadata.manifestRegistry, activate: true,
  });
  function registeredTool(name) {
    const matches = registry.tools.filter(entry => entry.pluginId === "memory-core" && entry.names.includes(name));
    if (matches.length !== 1) throw Error("Expected a single registered memory-core tool: " + name);
    return options => matches[0].factory({ ...options, config: cfg, getRuntimeConfig: () => cfg });
  }
  const host = await imp("dist/plugin-sdk/memory-host-search.js");
  const configRuntime = await imp("dist/plugin-sdk/runtime-config-snapshot.js");
  const { i: resolveWorkspace } = await imp("dist/config-utils-uzjTFpZ1.mjs");
  const { recordShortTermRecalls } = await imp("dist/short-term-promotion-BjPaWHiV.mjs");
  const { v: readRecall } = await imp("dist/dreaming-dreams-file-BDSlVgsf.mjs");
  const { x: writeIngestion, y: readIngestion } = await imp("dist/session-ingestion-CS2EPk_t.mjs");
  return {
    resolveWorkspace, configRuntime, createMemorySearchTool: registeredTool("memory_search"),
    createMemoryGetTool: registeredTool("memory_get"), recordShortTermRecalls, readRecall, writeIngestion, readIngestion,
    getManager: async agentId => (await host.getActiveMemorySearchManager({ cfg, agentId })).manager,
    closeManagers: async () => {
      await host.closeActiveMemorySearchManagers(cfg);
      const agent = await imp("dist/openclaw-agent-db-lifecycle-CzyzGzzW.mjs");
      const state = await imp("dist/openclaw-state-db-cache-BpHCmKB5.mjs");
      await agent.closeOpenClawAgentDatabasesAsync();
      await state.closeOpenClawStateDatabaseAsync();
    },
  };
}
