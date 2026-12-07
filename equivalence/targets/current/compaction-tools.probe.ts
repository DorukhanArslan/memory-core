// Runs beside the pinned OpenClaw compaction harness in an isolated Vitest worker.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { gateAgentToolExecution } from "../agent-tool-availability.js";
import { createStubTool } from "../test-helpers/agent-tool-stubs.js";
import { useCompactHooksSessionFixture } from "./compact.hooks.fixture.test-support.js";
import {
  createAgentSessionMock, createOpenClawCodingToolsMock, limitHistoryTurnsMock,
  loadCompactHooksHarness, resolveModelMock, sanitizeSessionHistoryMock,
  sessionCompactImpl, sessionMessages,
} from "./compact.hooks.harness.js";
import { createCompactHooksResolvedModel } from "./compact.hooks.metadata.test-support.js";

const input = JSON.parse(readFileSync(process.env.COMPACTION_FIXTURE!, "utf8"));
const key = "agent:main:comparison";
const fixture = useCompactHooksSessionFixture(key);
let harness: Awaited<ReturnType<typeof loadCompactHooksHarness>>;
let config: typeof import("../../config/runtime-snapshot.js");
beforeAll(async () => {
  harness = await loadCompactHooksHarness();
  const routeMocks = await import("../../plugins/provider-runtime.js");
  vi.doMock("../../plugins/provider-runtime.js", async (importOriginal) => ({
    ...await importOriginal<typeof import("../../plugins/provider-runtime.js")>(), ...routeMocks,
  }));
  config = await import("../../config/runtime-snapshot.js");
  await fixture.prepare();
});
afterEach(() => config.clearRuntimeConfigSnapshot());

for (const [mode, scenario] of Object.entries<{ refused: string[], history: string[] }>(input.cases)) {
  it(`captures ${mode} tool history at compaction`, async () => {
    const { sessionId, workspaceDir } = await fixture.prepareSession();
    config.setRuntimeConfigSnapshot({});
    resolveModelMock.mockImplementation(() => {
      const model = createCompactHooksResolvedModel(input.model.provider, input.model.id);
      return { ...model, model: { ...model.model, api: input.model.api } };
    });
    const executions: string[] = [];
    const tools = input.tools.map((name: string) => {
      const original = { ...createStubTool(name), parameters: input.parameters };
      const tool = scenario.refused.includes(name)
        ? gateAgentToolExecution(original, "Unavailable on this turn")
        : original;
      const execute = tool.execute;
      tool.execute = (...args) => {
        executions.push(name);
        return execute(...args);
      };
      return tool;
    });
    createOpenClawCodingToolsMock.mockReturnValueOnce(tools);
    sessionMessages.splice(0, sessionMessages.length, ...scenario.history.map(id => structuredClone(input.records[id])), input.foreground);

    // The upstream hook suite normally stubs replay and limits history. Restore
    // their production implementations before observing the compactor's input.
    const replay = await vi.importActual<typeof import("./replay-history.js")>("./replay-history.js");
    type SanitizeInput = Parameters<typeof replay.sanitizeSessionHistory>[0];
    sanitizeSessionHistoryMock.mockImplementation(params => replay.sanitizeSessionHistory(params as SanitizeInput));
    vi.mocked((await import("./replay-history.js")).validateReplayTurns)
      .mockImplementation(replay.validateReplayTurns);
    const history = await vi.importActual<typeof import("./history.js")>("./history.js");
    limitHistoryTurnsMock.mockImplementation(history.limitHistoryTurns);

    let messages: unknown[] | null = null;
    const finish = sessionCompactImpl.getMockImplementation()!;
    sessionCompactImpl.mockImplementationOnce(async () => {
      const { session } = await createAgentSessionMock.mock.results[0].value;
      messages = structuredClone(session.messages);
      return finish();
    });
    const result = await harness.compactEmbeddedAgentSessionDirect({
      agentId: "main", sessionId, sessionKey: key, sessionFile: key,
      provider: input.model.provider, model: input.model.id, workspaceDir: join(workspaceDir, "workspace"),
    });
    if (!result.ok && !result.reason?.startsWith("invalid_replay_transcript:")) {
      throw new Error(result.reason ?? "Unexpected native compaction failure");
    }
    expect(sessionCompactImpl).toHaveBeenCalledTimes(result.ok ? 1 : 0);
    expect(sanitizeSessionHistoryMock).toHaveBeenCalledTimes(1);
    const options = createAgentSessionMock.mock.calls[0][0] as { customTools: { name: string }[] };
    const sanitize = sanitizeSessionHistoryMock.mock.calls[0][0] as SanitizeInput;
    if (!sanitize.allowedToolNames) throw new Error("Missing compaction replay allowlist");
    writeFileSync(join(process.env.COMPACTION_RESULTS!, mode + ".json"), JSON.stringify({
      definitions: options.customTools.map(tool => tool.name).sort(),
      replayAllowlist: [...sanitize.allowedToolNames].sort(), messages, executions,
      outcome: result.ok ? "compacted" : "rejected", ...(result.ok ? {} : { reason: result.reason }),
    }));
  });
}
