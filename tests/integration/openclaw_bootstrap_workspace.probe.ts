import fs from "node:fs/promises";
import path from "node:path";
import { it, vi } from "vitest";
import { buildSessionStartupContextPrelude } from "../auto-reply/reply/startup-context.js";
import { buildBootstrapInjectionStats } from "./bootstrap-budget.js";
import { resolveBootstrapContextForRun } from "./bootstrap-files.js";
import { buildBootstrapContextFiles } from "./embedded-agent-helpers/bootstrap.js";
import { filterProjectScopedCuratedContextFiles } from "./project-memory-bootstrap.js";
import { buildAgentSystemPrompt } from "./system-prompt.js";
import { loadWorkspaceBootstrapFiles } from "./workspace-file-read.js";
import { filterBootstrapFilesForSession } from "./workspace.js";

it("reads and budgets the same workspace for each session", async () => {
  const dir = process.env.STARTUP_CASE_DIR!;
  const workspaceDir = path.join(dir, "workspace");
  const { cases, now, projects } = JSON.parse(await fs.readFile(path.join(dir, "cases.json"), "utf8"));
  const files = await loadWorkspaceBootstrapFiles(workspaceDir);
  const results: Record<string, unknown> = {};
  for (const [name, sessionKey, kind, maxChars, totalMaxChars] of cases) {
    const chatType = ["group", "channel", "direct"].includes(kind) ? kind : undefined;
    const selected = filterBootstrapFilesForSession(files, { workspaceDir, sessionKey, chatType });
    const warnings: string[] = [];
    const context = buildBootstrapContextFiles(selected, { maxChars, totalMaxChars, warn: msg => warnings.push(msg) });
    results[name] = { selected: selected.map(file => file.name), context, warnings,
      stats: buildBootstrapInjectionStats({ bootstrapFiles: selected, injectedFiles: context }) };
  }
  const names = ["MEMORY.md", "USER.md", "AGENTS.md"];
  const projectFiles = await Promise.all(names.map(async name => ({
    path: name, content: (await fs.readFile(path.join(dir, "projects", name), "utf8")).trim(),
  })));
  results.projects = [0, 1, 2].map(n => Object.fromEntries(filterProjectScopedCuratedContextFiles({
    contextFiles: projectFiles, activeProjectKeys: projects.slice(0, n),
  }).map(file => [file.path, file.content])));
  const limitedDir = path.join(dir, "truncated");
  const { contextFiles } = await resolveBootstrapContextForRun({
    workspaceDir: limitedDir, agentId: "main", sessionKey: "agent:main:main",
    config: { agents: { defaults: { bootstrapMaxChars: 300 } } },
  });
  const prompt = buildAgentSystemPrompt({ workspaceDir: limitedDir, contextFiles, activeProjectKeys: [] });
  results.truncatedPrivateEntries = ["MEMORY.md", "USER.md"].filter(name => prompt.includes("Private " + name));
  vi.spyOn(Date, "now").mockReturnValue(now);
  try {
    const daily = [];
    for (const [maxFileChars, maxTotalChars] of [[1200, 2800], [48, 150]]) {
      daily.push(await buildSessionStartupContextPrelude({ workspaceDir,
        cfg: { agents: { defaults: { userTimezone: "UTC", startupContext: { maxFileChars, maxTotalChars } } } } }));
    }
    await fs.writeFile(path.join(dir, "result.json"), JSON.stringify({ ...results, daily }));
  } finally {
    vi.restoreAllMocks();
  }
}, 120_000);
