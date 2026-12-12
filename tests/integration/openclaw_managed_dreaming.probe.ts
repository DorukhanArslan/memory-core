import fs from "node:fs/promises";
import path from "node:path";
import { createTestPluginApi } from "openclaw/plugin-sdk/plugin-test-api";
import { createPluginRuntimeMock } from "openclaw/plugin-sdk/plugin-test-runtime";
import { setRuntimeConfigSnapshot } from "openclaw/plugin-sdk/runtime-config-snapshot";
import { MEMORY_DREAMING_SYSTEM_EVENT_TEXT } from "openclaw/plugin-sdk/memory-core-host-status";
import { it, vi } from "vitest";
import { recordMemoryArtifactWriteProvenance } from "../../../src/memory/memory-artifact-provenance.js";
import { registerShortTermPromotionDreaming } from "./dreaming.js";
import { readPhaseSignalStore } from "./short-term-promotion-store.js";
import { configureMemoryCoreDreamingStateForTests } from "./test-helpers.js";

function hook(workspaceDir, deep, enabled, complete?, budget?) {
  const config = { agents: { defaults: {workspace: workspaceDir, ...(budget ? {bootstrapMaxChars: budget} : {})}, entries: {main: {workspace: workspaceDir}}},
    plugins: {entries: {"memory-core": {config: {dreaming: {enabled, timezone: "UTC",
      storage: {mode: "separate", separateReports: true}, phases: {
        light: {enabled: true}, rem: {enabled: true}, deep}}}}}}};
  setRuntimeConfigSnapshot(config);
  const runtime = createPluginRuntimeMock();
  runtime.config.current = () => config;
  runtime.subagent = complete ? {...runtime.subagent, complete} : undefined;
  const on = vi.fn();
  registerShortTermPromotionDreaming(createTestPluginApi({id: "memory-core", runtime, on, config}));
  const beforeReply = on.mock.calls.find(([name]) => name === "before_agent_reply")[1];
  return (trigger, cleanedBody) => beforeReply({cleanedBody}, {trigger, workspaceDir,
    agentId: "main", sessionKey: "agent:main:main"});
}

it("runs the registered dreaming hook and reads published reports and phase signals", async () => {
  const root = process.env.DREAM_CASE_DIR!;
  const f = JSON.parse(await fs.readFile(path.join(root, "cases.json"), "utf8"));
  await configureMemoryCoreDreamingStateForTests();
  vi.spyOn(Date, "now").mockReturnValue(f.now);
  const observed = {gates: []};
  for (const [trigger, body, enabled] of f.gates) {
    const run = hook(path.join(root, "ref-gates"), {limit: 0}, enabled);
    observed.gates.push((await run(trigger, body)) ?? null);
  }
  for (const [name, promote, useModel] of f.profiles) {
    const workspace = path.join(root, "ref-" + name);
    await fs.mkdir(path.join(workspace, "memory"), {recursive: true});
    await fs.writeFile(path.join(workspace, "memory", f.day + ".md"), `# ${f.day}\n\n- ${f.fact}\n`);
    if (name === "failed report") {
      await fs.mkdir(path.join(workspace, "memory", "dreaming"));
      await fs.writeFile(path.join(workspace, "memory", "dreaming", "rem"), "occupied");
    }
    if (name === "budget") await fs.writeFile(path.join(workspace, "MEMORY.md"), "Keep this owner-approved note.\n");
    if (name === "untrusted") {
      const relativePath = `memory/${f.day}.md`;
      await recordMemoryArtifactWriteProvenance({workspaceDir: workspace, relativePath, contentBefore: "",
        contentAfter: await fs.readFile(path.join(workspace, relativePath), "utf8"), originClass: "untrusted",
        observedAt: f.now});
    }
    const calls = [];
    const complete = async request => {
      calls.push(request.message);
      return {text: "A blue notebook rested beside the quiet pier."};
    };
    const run = hook(workspace, {minScore: promote ? 0 : 1, minRecallCount: promote ? 0 : 100,
      minUniqueQueries: 0}, true, useModel ? complete : undefined, name === "budget" ? 120 : undefined);
    const outcome = await run("heartbeat", MEMORY_DREAMING_SYSTEM_EVENT_TEXT);
    const files = {};
    for (const file of f.files) {
      try { files[file] = await fs.readFile(path.join(workspace, file), "utf8"); }
      catch (err) { if (!["ENOENT", "ENOTDIR"].includes(err.code)) throw err; files[file] = null; }
    }
    observed[name] = {outcome, calls, files,
      signals: (await readPhaseSignalStore(workspace, new Date(f.now).toISOString())).entries};
  }
  await fs.writeFile(path.join(root, "observed.json"), JSON.stringify(observed));
}, 180_000);
