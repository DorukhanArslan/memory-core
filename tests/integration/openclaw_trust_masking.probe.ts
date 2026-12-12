import fs from "node:fs/promises";
import path from "node:path";
import { expect, it } from "vitest";
import { applyLoggingConfig } from "../logging/logger.js";
import { readLoggingConfig } from "../logging/config.js";
import { setRuntimeConfigSnapshot } from "../config/runtime-snapshot.js";
import { upsertSessionEntryCore } from "../config/sessions/session-accessor.js";
import { formatErrorMessage } from "../infra/errors.js";
import { readMemoryArtifactProvenance } from "../memory/memory-artifact-provenance.js";
import { createOpenClawCodingTools } from "./agent-tools.js";
import { createAgentTurnTaintState } from "./embedded-agent-runner/run/turn-taint-state.js";
import { SessionManager } from "./sessions/session-manager.js";

it("stores pattern-masked messages and reports the same pattern in errors", async () => {
  const root = process.env.TRUST_CASE_DIR!;
  const fixture = JSON.parse(await fs.readFile(path.join(root, "fixture.json"), "utf8"));
  setRuntimeConfigSnapshot({logging: {redactPatterns: fixture.patterns}});
  applyLoggingConfig({redactPatterns: fixture.patterns});
  expect(readLoggingConfig()?.redactPatterns).toEqual(fixture.patterns);
  const scope = {agentId: "main", sessionId: "masking", sessionKey: "agent:main:main",
    storePath: path.join(root, "native-agent.sqlite")};
  await upsertSessionEntryCore(scope, {sessionId: scope.sessionId, updatedAt: 1});
  const manager = await SessionManager.openAsync(scope, root);
  for (const message of fixture.messages) await manager.appendMessageAsync(message);
  const read = async () => (await SessionManager.openAsync(scope, root)).getBranch()
    .filter(row => row.type === "message").map(row => row.message.content);
  await fs.writeFile(path.join(root, "mask-native.json"), JSON.stringify({
    original: manager.getBranch().filter(row => row.type === "message").map(row => row.message.content),
    reopened: await read(), error: formatErrorMessage(new Error(fixture.error)),
  }));
});

it("marks a permitted daily write after network content and prevents writes outside that file", async () => {
  const root = process.env.TRUST_CASE_DIR!;
  const fixture = JSON.parse(await fs.readFile(path.join(root, "fixture.json"), "utf8"));
  const workspaceDir = path.join(root, "native");
  const taint = createAgentTurnTaintState();
  const tools = createOpenClawCodingTools({workspaceDir, config: {plugins: {slots: {memory: "none"}}},
    sessionKey: "agent:main:main", sessionId: "s1", trigger: "memory", memoryFlushWritePath: fixture.target,
    senderIsOwner: true, isTurnTainted: taint.isTainted});
  const write = tools.find(tool => tool.name === "write")!;
  const rows = [];
  for (const step of fixture.steps) {
    if (step.event) taint.observe(step.event);
    let ok = true;
    try { await write.execute("write", {path: step.file, content: step.text}); } catch { ok = false; }
    const record = await readMemoryArtifactProvenance({workspaceDir, relativePath: fixture.target});
    rows.push({ok, tainted: taint.isTainted(), origin: record?.originClass ?? null,
      target: await fs.readFile(path.join(workspaceDir, fixture.target), "utf8"),
      control: await fs.readFile(path.join(workspaceDir, fixture.control), "utf8")});
  }
  await fs.writeFile(path.join(root, "trust-native.json"), JSON.stringify(rows));
});
