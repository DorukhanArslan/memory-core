import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { runRecoveryIndexRepairRuntime } from "../../recovery-index-repair-runtime.mjs";

const FIELDS = new Map([
  ["derived-text", {
    sql: "UPDATE memory_index_chunks_fts SET text = ? WHERE path = ?",
    args: ["staledomequartz", "MEMORY.md"],
  }],
  ["provenance-row", {
    sql: "UPDATE memory_index_chunk_provenance SET supersedes_key = ? WHERE chunk_id IN " +
      "(SELECT id FROM memory_index_chunks WHERE path = ?)",
    args: ["missing-origin-record", "MEMORY.md"],
  }],
]);

function checkFixture({id, operation, input}) {
  const kind = input?.kind;
  if (operation !== "recovery-index-repair-runtime" || !FIELDS.has(kind) || id !== "recovery-index-repair-" + kind) {
    throw Error("Expected an original persisted index repair fixture");
  }
  assert.deepEqual(input, {
    kind, files: {
      "MEMORY.md": "# Observatory\n\nThe observatory keeps its brass telescope in the eastern dome.\n",
      "memory/2026-01-01.md": "# Field journal\n\nA blue heron nests near the riverbank.\n",
    },
    target: "MEMORY.md", mtimeMs: 1700000000000, nowMs: 1800000000000,
    stages: ["published", "damaged", "repaired", "repeated"], damage: FIELDS.get(kind),
    searches: ["observatory", "staledomequartz", "riverbank"],
  });
}

async function runtimeIdentity() {
  const execPath = await fs.realpath(process.execPath);
  return {
    execPath, nodeVersion: process.version, icuVersion: process.versions.icu, unicodeVersion: process.versions.unicode,
    sha256: createHash("sha256").update(await fs.readFile(execPath)).digest("hex"),
  };
}

async function activate({load, cfg, workspace, cleanup}) {
  const validation = (await load("dist/validation-core-CrjDHzrW.mjs")).validateConfigObjectRaw(cfg);
  if (!validation.ok) throw Error(JSON.stringify(validation.issues));
  const config = await load("dist/plugin-sdk/runtime-config-snapshot.js");
  cleanup.defer(() => config.clearRuntimeConfigSnapshot());
  config.setRuntimeConfigSnapshot(cfg);
  const state = await load("dist/openclaw-state-db-cache-BpHCmKB5.mjs");
  cleanup.defer(() => state.closeOpenClawStateDatabaseAsync());
  const agent = await load("dist/openclaw-agent-db-lifecycle-CzyzGzzW.mjs");
  cleanup.defer(() => agent.closeOpenClawAgentDatabasesAsync());
  const metadata = (await load("dist/plugin-metadata-snapshot-Dp8-kX5B.mjs"))
    .loadPluginMetadataSnapshot({config: cfg, workspaceDir: workspace});
  const loader = await load("dist/loader-runtime-load-58WR6Xz8.mjs");
  const registry = await loader.loadAndActivateRootPluginRegistry({
    config: cfg, workspaceDir: workspace, onlyPluginIds: ["memory-core"],
    manifestRegistry: metadata.manifestRegistry, discovery: metadata.discovery, activate: true,
  });
  if (!registry.plugins.some(plugin => plugin.id === "memory-core" && plugin.status === "loaded")) {
    throw Error("The released memory-core plugin did not activate");
  }
}

async function writeFixtureField({manager, base, damage}) {
  // Only initialize the prescribed stale field in the private database created by this manager.
  const ownedDatabase = path.join(base, "state/agents/main/agent/openclaw-agent.sqlite");
  const main = manager.db.prepare("PRAGMA database_list").all().find(row => row.name === "main");
  if (main?.file !== ownedDatabase || manager.status().dbPath !== ownedDatabase ||
      await fs.realpath(ownedDatabase) !== ownedDatabase) {
    throw Error("The fixture database does not belong to this manager");
  }
  const writer = new DatabaseSync(ownedDatabase);
  try {
    const result = writer.prepare(damage.sql).run(...damage.args);
    if (result.changes !== 1) throw Error("Expected one stale field in the published note");
    return result;
  } finally {
    writer.close();
  }
}

export async function observeRecoveryIndex(definition, {packageRoot, evidence}) {
  checkFixture(definition);
  return runRecoveryIndexRepairRuntime(definition.input, {
    runtimeRoot: packageRoot, evidenceDirectory: process.cwd(),
    target: {
      agents: workspace => ({ownership: "explicit", entries: {main: {workspace}}, defaults: {workspace}}),
      runtimeIdentity, activate, writeFixtureField,
      recordCapture(capture) { evidence.diagnostic = capture; },
    },
  });
}
