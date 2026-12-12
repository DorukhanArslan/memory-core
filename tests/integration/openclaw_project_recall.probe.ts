import fs from "node:fs/promises";
import path from "node:path";
import { it, vi } from "vitest";
import { setRuntimeConfigSnapshot } from "openclaw/plugin-sdk/runtime-config-snapshot";
import { recordMemoryArtifactWriteProvenance } from "../../../../src/memory/memory-artifact-provenance.js";
import { prepareProjectMemoryBootstrap } from "../../../../src/agents/project-memory-bootstrap.js";
import { createEmptyPluginRegistry } from "../../../../src/plugins/registry-empty.js";
import { registerMemoryCapability } from "../../../../src/plugins/memory-state.js";
import { setActivePluginRegistry, clearActivePluginRegistry } from "../../../../src/plugins/runtime.js";
import { createMemoryRuntime } from "../runtime-provider.js";
import { closeAllMemorySearchManagers } from "./index.js";
import { runInMemoryTestBackgroundContext } from "./background-context.test-support.js";

it("prepares current project facts from the selected Markdown memory manager under a deadline", async () => {
  const root = process.env.PROJECT_CASE_DIR!;
  const workspace = path.join(root, "native");
  const fixture = JSON.parse(await fs.readFile(path.join(root, "fixture.json"), "utf8"));
  const cfg = {agents: {defaults: {workspace}, entries: {main: {workspace}}},
    memory: {search: {provider: "none", sources: ["memory"], sync: {watch: false}, rememberAcrossConversations: false}}};
  setRuntimeConfigSnapshot(cfg);
  setActivePluginRegistry(createEmptyPluginRegistry());
  const runtime = createMemoryRuntime({runInBackgroundContext: runInMemoryTestBackgroundContext});
  registerMemoryCapability("memory-core", {runtime});
  const {manager, error} = await runtime.getMemorySearchManager({cfg, agentId: "main"});
  if (!manager) throw new Error(error || "Missing manager");
  const project = (keys: string[]) => prepareProjectMemoryBootstrap({cfg, agentId: "main", activeProjectKeys: keys});
  const observed = [];
  try {
    await manager.sync({force: true, reason: "project-recall-fixture"});
    await manager.listCuratedProjectCandidates({activeProjectKeys: fixture.keys, limit: 48});
    for (const keys of [[], fixture.keys.slice(0, 1), fixture.keys]) {
      observed.push((await project(keys)).join("\n"));
    }
    const release = Promise.withResolvers<void>();
    const finished = Promise.withResolvers<void>();
    const candidates = manager.listCuratedProjectCandidates!.bind(manager);
    const slow = vi.spyOn(manager, "listCuratedProjectCandidates").mockImplementationOnce(async options => {
      await release.promise;
      try {return await candidates(options);} finally {finished.resolve();}
    });
    let timed;
    try {
      timed = (await project(fixture.keys)).join("\n");
    } finally {
      release.resolve();
      await finished.promise;
      slow.mockRestore();
    }
    const recovered = (await project(fixture.keys)).join("\n");
    const note = path.join(workspace, "MEMORY.md");
    const before = await fs.readFile(note, "utf8");
    const after = before + "- Later change.\n";
    await fs.writeFile(note, after);
    await recordMemoryArtifactWriteProvenance({workspaceDir: workspace, relativePath: "MEMORY.md",
      contentBefore: before, contentAfter: after, originClass: "untrusted", observedAt: 123});
    await manager.sync({force: true, reason: "quarantined-root"});
    await fs.writeFile(path.join(root, "native.json"), JSON.stringify({observed, timed,
      recovered, quarantined: (await project(fixture.keys)).join("\n")}));
  } finally {
    await closeAllMemorySearchManagers();
    clearActivePluginRegistry();
  }
}, 120_000);
