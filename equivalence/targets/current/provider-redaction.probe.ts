// Run in separate Vitest processes for the original turn and for its first follow-up.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { AgentMessage } from "../runtime/index.js";
import { Type } from "typebox";
import { expect, it } from "vitest";
import { setRuntimeConfigSnapshot } from "../../config/runtime-snapshot.js";
import { upsertSessionEntryCore } from "../../config/sessions/session-accessor.js";
import { redactSensitiveText } from "../../logging/redact.js";
import { isSecretValueRegisteredForRedaction, registerSecretValueForRedaction } from "../../logging/secret-redaction-registry.js";
import { guardSessionManager } from "../session-tool-result-guard-wrapper.js";
import {
  createAssistant, createAssistantResultStream, createTestSession,
  registerAgentSessionLoopTestLifecycle, streamMocks, testModel,
} from "./agent-session-loop-correctness.test-support.js";
import { SessionManager } from "./session-manager.js";

const root = process.env.REDACTION_RESULTS!;
const phase = process.env.REDACTION_PHASE!;
const writing = phase === "write";
const fixture = JSON.parse(readFileSync(process.env.REDACTION_FIXTURE!, "utf8"));
registerAgentSessionLoopTestLifecycle();

function observe(messages: AgentMessage[]) {
  const ids = new Set(messages.flatMap(row => row.role === "assistant"
    ? row.content.flatMap(block => block.type === "toolCall" && block.name === "lookup" ? [block.id] : [])
    : []));
  return {
    content: messages.flatMap(row => row.role === "toolResult" && row.toolName === "lookup" &&
      ids.has(row.toolCallId) ? [row.content] : []),
    rawValuePresent: JSON.stringify(messages).includes(fixture.secret),
  };
}

it("captures the provider callback and the stored tool result on each route", async () => {
  setRuntimeConfigSnapshot({});
  expect(isSecretValueRegisteredForRedaction(fixture.secret)).toBe(false);
  if (writing) {
    registerSecretValueForRedaction(fixture.secret);
    expect(redactSensitiveText(fixture.text, {mode: "off"})).toBe(fixture.expectedText);
  }
  const rows: Record<string, Record<string, ReturnType<typeof observe>>> = {};
  type Route = Pick<typeof testModel, "provider" | "api" | "id">;
  for (const [name, route] of Object.entries<Route>(fixture.routes)) {
    const scope = {agentId: "main", sessionId: name, sessionKey: "agent:main:" + name.toLowerCase(),
      storePath: join(root, "openclaw-agent.sqlite")};
    if (writing) await upsertSessionEntryCore(scope, {sessionId: name, updatedAt: 1});
    const manager = guardSessionManager(await SessionManager.openAsync(scope, root), scope);
    const record: Record<string, ReturnType<typeof observe>> = {};
    rows[name] = record;
    if (!writing) {
      record.history = observe(manager.getBranch().flatMap(e => e.type === "message" ? [e.message] : []));
    }
    const model = {...testModel, ...route};
    const calls: string[] = [];
    const requests: ReturnType<typeof observe>[] = [];
    streamMocks.streamSimple.mockImplementation((activeModel, context) => {
      expect([activeModel.provider, activeModel.api, activeModel.id]).toEqual([route.provider, route.api, route.id]);
      requests.push(observe(context.messages));
      const first = writing && requests.length === 1;
      return createAssistantResultStream(createAssistant(activeModel, first
        ? [{type: "toolCall", id: "calllookup", name: "lookup", arguments: {}}] : "Done.", first ? "toolUse" : "stop"));
    });
    const {session} = await createTestSession({model, sessionManager: manager, customTools: [{
      name: "lookup", label: "Lookup", description: "Read the sample note.", parameters: Type.Object({}),
      async execute(callId) {
        calls.push(callId);
        return {content: [{type: "text", text: fixture.text}], details: {}};
      },
    }]});
    await session.prompt(writing ? "Read the sample note." : "Continue.");
    expect(calls).toEqual(writing ? ["calllookup"] : []);
    expect(requests).toHaveLength(writing ? 2 : 1);
    record[writing ? "live" : "replay"] = requests.at(-1)!;
  }
  writeFileSync(join(root, "redaction-" + phase + ".json"), JSON.stringify(rows));
}, 120_000);
