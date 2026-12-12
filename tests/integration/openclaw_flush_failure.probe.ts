import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { clearRuntimeConfigSnapshot, setRuntimeConfigSnapshot } from "../../config/config.js";
import { loadSessionEntry, replaceSessionEntry } from "../../config/sessions/session-accessor.js";
import { clearMemoryPluginState } from "../../plugins/memory-state.js";
import { runMemoryFlushIfNeeded } from "./agent-runner-memory.js";
import { createFreshSessionEntry } from "./agent-runner-memory.test-support.js";
import { createTestFollowupRun, installAgentRunnerMemoryFixture, withTestModelContextTokens } from "./agent-runner.test-fixtures.js";

it("reads the persisted flush decision after each failed daily-file preparation", async () => {
  const root = process.env.FLUSH_CASE_DIR!;
  const { key, day, cycles } = JSON.parse(await fs.readFile(path.join(root, "failure.json"), "utf8"));
  const workspaceDir = path.join(root, "workspace");
  const scope = { sessionKey: key, storePath: path.join(root, "sessions.json"), sessionId: "file-failure" };
  const followupRun = createTestFollowupRun({ ...scope, workspaceDir });
  const defaultModel = followupRun.run.model!;
  const cfg = withTestModelContextTokens({ cfg: {}, followupRun, defaultModel, contextTokens: 128_000 });
  const observations = [];
  try {
    setRuntimeConfigSnapshot(cfg);
    installAgentRunnerMemoryFixture(() => ({
      softThresholdTokens: 4000, reserveTokensFloor: 20000, forceFlushTranscriptBytes: 2048,
      prompt: "Save a durable note.", systemPrompt: "Use the daily note.", relativePath: day,
    }));
    await replaceSessionEntry(scope, createFreshSessionEntry({
      sessionId: scope.sessionId, compactionCount: cycles[0], totalTokens: 176_010,
    }));
    for (const cycle of cycles) {
      let entry = loadSessionEntry(scope)!;
      if (entry.compactionCount !== cycle) {
        await replaceSessionEntry(scope, { ...entry, compactionCount: cycle });
        entry = loadSessionEntry(scope)!;
      }
      const result = await runMemoryFlushIfNeeded({
        cfg, followupRun, defaultModel, sessionEntry: entry, sessionKey: key,
        sessionStore: { [key]: entry }, storePath: scope.storePath, promptForEstimate: "",
      });
      const saved = loadSessionEntry(scope)!;
      observations.push({ cycle: saved.compactionCount, state: saved.memoryFlush, outcome: result.outcome });
    }
    await fs.writeFile(path.join(root, "failures.json"), JSON.stringify(observations));
  } finally {
    clearRuntimeConfigSnapshot();
    clearMemoryPluginState();
  }
}, 120_000);
