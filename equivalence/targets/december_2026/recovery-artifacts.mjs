// Bind the published memory plugin's artifact repair to its registered state store.
import fs from "node:fs/promises";
import {runRecoveryArtifactRepairRuntime} from "../../recovery-artifact-repair-runtime.mjs";

export async function observeRecoveryArtifact(definition, {packageRoot}) {
  return runRecoveryArtifactRepairRuntime(definition.input, {
    runtimeRoot: packageRoot,
    evidenceDirectory: process.cwd(),
    openclawVersion: "v2026.12.3",
    bindOwners: bindDecemberOwners,
  });
}

async function bindDecemberOwners({owner, raw, workspace, env, corpus}) {
  const config = {
    agents: {defaults: {workspace}, ownership: "explicit", entries: {main: {workspace}}},
    memory: {search: {provider: "none", fallback: "none"}},
  };
  await fs.writeFile(env.OPENCLAW_CONFIG_PATH, JSON.stringify(config), {flag: "wx"});
  raw.authorityOwners = [];
  const authority = (module, alias) => owner(module, alias, raw.authorityOwners);
  const configModule = "dist/plugin-sdk/runtime-config-snapshot.js";
  const setConfig = await authority(configModule, "setRuntimeConfigSnapshot");
  const clearConfig = await authority(configModule, "clearRuntimeConfigSnapshot");
  const loadMetadata = await authority("dist/plugin-metadata-snapshot-Dp8-kX5B.mjs", "loadPluginMetadataSnapshot");
  const activate = await authority("dist/loader-runtime-load-58WR6Xz8.mjs", "loadAndActivateRootPluginRegistry");
  const getInstance = await authority("dist/plugin-instance-scope-Cs0gETZa.mjs", "a");
  const captureSource = await authority("dist/plugin-setup-module-DMh05VYv.mjs", "f");
  const state = "dist/dreaming-state-Cet9ZTRp.mjs";
  const configure = await owner(state, "f");
  const open = await owner("dist/plugin-sdk/plugin-state-store-runtime.js", "createPluginStateKeyedStore");
  const closeState = await owner("dist/openclaw-state-db-BE8ZFbVw.mjs", "closeOpenClawStateDatabaseAsync");
  const close = async () => {
    try {
      await closeState();
      raw.storeClosed = true;
    } finally {
      clearConfig();
      raw.configCleared = true;
    }
  };
  setConfig(config);
  try {
    const metadata = loadMetadata({config, workspaceDir: workspace});
    const registry = await activate({
      config, workspaceDir: workspace, onlyPluginIds: ["memory-core"],
      manifestRegistry: metadata.manifestRegistry, discovery: metadata.discovery, activate: true,
    });
    const plugin = registry.plugins.find(entry => entry.id === "memory-core" && entry.status === "loaded");
    const instance = plugin && getInstance(plugin);
    if (!instance) throw Error("Missing the registered memory plugin instance");
    // The published bundled-runtime facade uses this live instance check when opening plugin state.
    const assertCurrent = () => instance.run(() => {});
    const source = captureSource(instance, assertCurrent);
    if (!source) throw Error("The active memory plugin has no operation source");
    const openStore = options => open(plugin.id, {...options, env}, assertCurrent, source);
    configure(openStore);
    raw.plugin = {id: plugin.id, status: plugin.status, source: plugin.source};
    const seed = await owner(state, "x");
    const read = await owner("dist/dreaming-dreams-file-BDSlVgsf.mjs", "_");
    const api = "dist/extensions/memory-core/runtime-api.js";
    const audit = await owner(api, corpus ? "auditDreamingArtifacts" : "auditShortTermPromotionArtifacts");
    const repair = await owner(api, corpus ? "repairDreamingArtifacts" : "repairShortTermPromotionArtifacts");
    const implementation = corpus ? "dist/dreaming-repair-Bh4XjnIb.mjs" : "dist/short-term-promotion-CaW2XC84.mjs";
    if (audit !== await authority(implementation, corpus ? "t" : "n")
        || repair !== await authority(implementation, corpus ? "n" : "a")) {
      throw Error("Registered artifact repair does not own the selected exports");
    }
    return {close, openStore, seed, read, audit, repair};
  } catch (error) {
    await close();
    throw error;
  }
}
