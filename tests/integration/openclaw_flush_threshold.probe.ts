import fs from "node:fs/promises";
import path from "node:path";
import { expect, it, vi } from "vitest";
import { clearRuntimeConfigSnapshot, setRuntimeConfigSnapshot } from "../../config/config.js";
import { clearMemoryPluginState } from "../../plugins/memory-state.js";
import { runMemoryFlushIfNeeded } from "./agent-runner-memory.js";
import { createTestFollowupRun, installAgentRunnerMemoryFixture, withTestModelContextTokens } from "./agent-runner.test-fixtures.js";
import { createMockReplyOperation } from "./test-helpers.js";

const input = vi.hoisted(() => ({ bytes: 0, writable: true, privateSession: false }));
vi.mock("./agent-runner-memory-runtime.js", async importOriginal => ({
  ...await importOriginal<typeof import("./agent-runner-memory-runtime.js")>(),
  resolveMemoryFlushSandbox: async () => ({ writable: input.writable }),
}));
vi.mock("./agent-runner-memory-transcript-context.js", async importOriginal => ({
  ...await importOriginal<typeof import("./agent-runner-memory-transcript-context.js")>(),
  readSessionLogSnapshot: async () => {
    if (input.privateSession) throw new Error("private transcript was read");
    return { byteSize: input.bytes };
  },
  estimateContextTokensFromSessionTranscript: async () => undefined,
}));

it("observes whether the private flush starts on the supplied runtime snapshot", async () => {
  const root = process.env.FLUSH_CASE_DIR!;
  const fixture = JSON.parse(await fs.readFile(path.join(root, "cases.json"), "utf8"));
  const key = "agent:main:main";
  const followupRun = createTestFollowupRun({ sessionId: "boundary-case", sessionKey: key });
  const defaultModel = followupRun.run.model!;
  const cfg = withTestModelContextTokens({ cfg: {}, followupRun, defaultModel, contextTokens: fixture.window });
  const decisions: Record<string, boolean> = {};
  const admitted = new Error("reached memory_flushing");
  try {
    setRuntimeConfigSnapshot(cfg);
    installAgentRunnerMemoryFixture(() => ({
      softThresholdTokens: 4000, reserveTokensFloor: 20000, forceFlushTranscriptBytes: fixture.byteLimit,
      prompt: "Save a durable note.", systemPrompt: "Use the daily note.", relativePath: "memory/2026-12-12.md",
    }));
    for (const row of fixture.cases) {
      const sessionKey = row.key ?? key;
      Object.assign(input, { bytes: row.bytes, writable: row.writable, privateSession: !!row.key });
      const { replyOperation } = createMockReplyOperation({ key: sessionKey, sessionId: row.entry.sessionId });
      vi.spyOn(replyOperation, "setPhase").mockImplementation(phase => {
        expect(phase).toBe("memory_flushing");
        throw admitted;
      });
      try {
        const result = await runMemoryFlushIfNeeded({
          cfg, followupRun: createTestFollowupRun({ sessionId: row.entry.sessionId, sessionKey }),
          defaultModel, sessionEntry: row.entry, sessionKey,
          sessionStore: { [sessionKey]: row.entry }, promptForEstimate: "", replyOperation,
        });
        expect(result.outcome).toBe("skipped");
        decisions[row.name] = false;
      } catch (error) {
        if (error !== admitted) throw error;
        decisions[row.name] = true;
      }
    }
    await fs.writeFile(path.join(root, "decisions.json"), JSON.stringify(decisions));
  } finally {
    clearRuntimeConfigSnapshot();
    clearMemoryPluginState();
    vi.restoreAllMocks();
  }
}, 120_000);
