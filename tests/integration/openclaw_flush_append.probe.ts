import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { listMemoryArtifactProvenance } from "../memory/memory-artifact-provenance.js";
import { projectMemoryFlushWriteTool } from "./agent-tools.memory-flush.test-support.js";
import { createMemoryWriteProvenanceObserver } from "./memory-write-provenance.js";
import { createWriteTool } from "./sessions/tools/index.js";

it("observes the writer receipt, note bytes and provenance after each request", async () => {
  const root = process.env.FLUSH_CASE_DIR!;
  const f = JSON.parse(await fs.readFile(path.join(root, "append.json"), "utf8"));
  const workspaceDir = path.join(root, "workspace");
  const results = [];
  for (const { file, content, tainted } of f.writes) {
    const observer = createMemoryWriteProvenanceObserver({
      mutationRoot: workspaceDir, workspaceDir, sessionId: f.id, sessionKey: f.key,
      now: () => f.time, resolveOriginClass: () => tainted ? "untrusted" : "agent",
    });
    const tool = projectMemoryFlushWriteTool(createWriteTool(workspaceDir), {
      root: workspaceDir, relativePath: f.day, memoryWriteProvenance: observer,
    });
    let receipt;
    try {
      receipt = (await tool.execute("write", { path: file, content })).details;
    } catch (error) {
      receipt = { error: (error as Error).message };
    }
    results.push({ receipt, notes: await Promise.all([f.day, f.other].map(async file =>
      (await fs.readFile(path.join(workspaceDir, file))).toString("hex"))),
      records: await listMemoryArtifactProvenance({ workspaceDir }) });
  }
  await fs.writeFile(path.join(root, "result.json"), JSON.stringify(results));
}, 120_000);
