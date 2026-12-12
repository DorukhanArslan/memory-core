import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { createMemoryGetTool } from "./tools.js";

it("reads UTF-16 pages and enforces the configured workspace scope", async () => {
  const root = process.env.GET_CASE_DIR!;
  const workspace = path.join(root, "workspace");
  const cases = JSON.parse(await fs.readFile(path.join(root, "cases.json"), "utf8"));
  const results = [];
  for (const [limit, args] of cases) {
    const tool = createMemoryGetTool({ agentId: "main", agentSessionKey: "agent:main:main",
      config: { agents: { entries: { main: { workspace } }, defaults: { contextLimits: { memoryGetMaxChars: limit } } } } });
    if (!tool) throw new Error("memory_get unavailable");
    try {
      results.push((await tool.execute("read", args)).details);
    } catch (error) {
      if (!(error instanceof Error) || !("status" in error)) throw error;
      results.push({ inputError: error.message, status: error.status });
    }
  }
  await fs.writeFile(path.join(root, "native.json"), JSON.stringify(results));
}, 120_000);
