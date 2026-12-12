import fs from "node:fs/promises";
import { createServer, type ServerResponse } from "node:http";
import path from "node:path";
import { isMainThread } from "node:worker_threads";
import { text } from "node:stream/consumers";
import { expect, it, vi } from "vitest";
import { closeHttpServer, listenLoopback } from "../../../test/helpers/gateway-integration-fixtures.js";
import { makeUserMessage } from "../../../test/helpers/user-message.js";
import { modelDefinition } from "../../agents/model-auth.fixtures.test-support.js";
import { createSessionMaintenanceFollowup } from "../../agents/session-maintenance/run.js";
import { SessionManager } from "../../agents/sessions/session-manager.js";
import { makeAssistantMessageFixture } from "../../agents/test-helpers/assistant-message-fixtures.js";
import { ZERO_USAGE_FIXTURE } from "../../agents/test-helpers/usage-fixtures.js";
import { clearRuntimeConfigSnapshot, setRuntimeConfigSnapshot } from "../../config/config.js";
import { SESSION_TOTAL_TOKENS_VERSION } from "../../config/sessions.js";
import { loadSessionEntry, replaceSessionEntry } from "../../config/sessions/session-accessor.js";
import type { OpenClawConfig } from "../../config/types.openclaw.js";
import { setVerbose } from "../../globals.js";
import { clearMemoryPluginState } from "../../plugins/memory-state.js";
import { beginSessionEffect } from "../../sessions/session-controller.lifecycle.js";
import { runMemoryFlushIfNeeded, runSessionCompactionIfNeeded } from "./agent-runner-memory.js";
import { createTestFollowupRun, installAgentRunnerMemoryFixture } from "./agent-runner.test-fixtures.js";

function finish(response: ServerResponse, delta: object, reason: string) {
  for (const choice of [
    { index: 0, delta: { role: "assistant", ...delta }, finish_reason: null },
    { index: 0, delta: {}, finish_reason: reason },
  ]) {
    response.write(`data: ${JSON.stringify({
      id: "flush-probe", object: "chat.completion.chunk", created: 1, model: "owner-model",
      choices: [choice],
    })}\n\n`);
  }
  response.end("data: [DONE]\n\n");
}

// Each invocation ends before the other process opens the SQLite session store.
it("cancels or retries the private flush on the stored session", async () => {
  const root = process.env.FLUSH_CASE_DIR!;
  expect(isMainThread, "SQLite requires a host process").toBe(true);
  setVerbose(true);
  const retry = process.env.FLUSH_PHASE === "reopen";
  const f = JSON.parse(await fs.readFile(path.join(root, "case.json"), "utf8"));
  const workspaceDir = path.join(root, "workspace");
  const state = path.join(root, "state");
  const agentDir = path.join(state, "agents/main/agent");
  const scope = { agentId: "main", sessionId: f.id, sessionKey: f.key,
    storePath: path.join(state, "agents/main/sessions/sessions.json") };
  vi.stubEnv("OPENCLAW_STATE_DIR", state);
  vi.stubEnv("OPENCLAW_CONFIG_PATH", path.join(state, "openclaw.json"));
  await fs.mkdir(agentDir, { recursive: true });
  const controller = new AbortController();
  let requests = 0;
  let requestError: unknown;
  const server = createServer(async (request, response) => {
    try {
      expect(request.url).toBe("/v1/chat/completions");
      const { messages } = JSON.parse(await text(request));
      requests++;
      response.writeHead(200, { "content-type": "text/event-stream", connection: "close" });
      response.flushHeaders();
      if (retry && f.afterWrite && requests === 1) {
        finish(response, { tool_calls: [{ index: 0, id: "check", type: "function",
          function: { name: "read", arguments: JSON.stringify({ path: f.day }) },
        }] }, "tool_calls");
      } else if (retry) {
        if (f.afterWrite) {
          expect(messages.at(-1)?.role).toBe("tool");
          expect(JSON.stringify(messages.at(-1)?.content)).toContain(f.line.trim());
        }
        finish(response, { content: "NO_REPLY" }, "stop");
      } else if (f.afterWrite && requests === 1) {
        finish(response, { tool_calls: [{ index: 0, id: "save", type: "function",
          function: { name: "write", arguments: JSON.stringify({ path: f.day, content: f.line }) },
        }] }, "tool_calls");
      } else {
        if (f.afterWrite) {
          expect(messages.at(-1)?.role).toBe("tool");
          expect(await fs.readFile(path.join(workspaceDir, f.day), "utf8")).toBe(f.seed + f.line);
        }
        controller.abort(new Error("Owner cancelled flush"));
      }
    } catch (error) {
      requestError = error;
      controller.abort(error);
      response.destroy();
    }
  });
  const baseUrl = await listenLoopback(server);
  const provider = "test-provider";
  const model = "owner-model";
  const cfg: OpenClawConfig = {
    agents: { entries: { main: { workspace: workspaceDir } },
      defaults: { workspace: workspaceDir, model: { primary: `${provider}/${model}` } } },
    session: { store: scope.storePath }, tools: { profile: "coding" },
    models: { providers: { [provider]: { api: "openai-completions", apiKey: "fixture",
      baseUrl: `${baseUrl}/v1`, models: [modelDefinition(model, {
        name: "Owner fixture", reasoning: false, contextWindow: 128_000, contextTokens: 128_000,
      })] } } },
  };
  try {
    await fs.writeFile(process.env.OPENCLAW_CONFIG_PATH!, JSON.stringify(cfg));
    setRuntimeConfigSnapshot(cfg);
    if (!retry) {
      await replaceSessionEntry(scope, { sessionId: f.id, updatedAt: Date.now(),
        totalTokens: 132_000, totalTokensFresh: true, totalTokensVersion: SESSION_TOTAL_TOKENS_VERSION,
        compactionCount: f.cycle, memoryFlush: f.prior });
      const transcript = SessionManager.open(scope, workspaceDir);
      transcript.appendMessage(makeUserMessage(f.user, 1));
      transcript.appendMessage(makeAssistantMessageFixture({
        provider, model, api: "openai-completions", content: [{ type: "text", text: f.answer }],
        stopReason: "stop", errorMessage: undefined,
        usage: { ...ZERO_USAGE_FIXTURE, input: 132_000, output: 2, totalTokens: 132_002 },
      }));
    }
    const entry = loadSessionEntry(scope)!;
    if (retry) {
      const messages = SessionManager.open(scope, workspaceDir).buildSessionContext().messages;
      await fs.writeFile(path.join(root, "reopen.json"), JSON.stringify({
        id: entry.sessionId, cycle: entry.compactionCount, flush: entry.memoryFlush,
        messages: messages.map(m => [m.role, m.content]),
        note: (await fs.readFile(path.join(workspaceDir, f.day))).toString("hex"),
      }));
    }
    const foreground = createTestFollowupRun({ ...scope, sessionFile: scope.sessionKey,
      agentDir, workspaceDir, config: cfg, provider, model, messageProvider: "webchat",
      thinkLevel: "off", timeoutMs: 120_000, senderIsOwner: true });
    const maintenance = createSessionMaintenanceFollowup({ run: foreground.run, sessionEntry: entry,
      cfg, sessionKey: scope.sessionKey, provider, model, auth: {} });
    installAgentRunnerMemoryFixture(() => ({
      softThresholdTokens: 4_000, reserveTokensFloor: 8_192, forceFlushTranscriptBytes: 2097152,
      prompt: "Checkpoint durable notes. Reply NO_REPLY.", systemPrompt: "Write durable notes only.",
      relativePath: f.day,
    }));
    const admission = await beginSessionEffect({ scope: scope.storePath,
      identities: [f.key, f.id], signal: controller.signal, assertAllowed: () => controller.signal.throwIfAborted() });
    try {
      const params = { cfg, followupRun: foreground, promptForEstimate: "", defaultModel: model,
        sessionEntry: entry, sessionStore: { [f.key]: entry }, sessionKey: f.key,
        storePath: scope.storePath, abortSignal: controller.signal };
      let compactorStarted = false;
      const reachedCompactor = new Error("Observed the compaction start");
      const pending = admission.run(() => runSessionCompactionIfNeeded({
        ...params,
        beforeCompaction: async current => {
          const result = await runMemoryFlushIfNeeded({ ...params, followupRun: maintenance,
            sessionEntry: current, resolvedVerboseLevel: "off" });
          if (requestError) throw requestError;
          expect(result.outcome).toBe(retry ? "completed" : "failed");
          return result.sessionEntry;
        },
        onCompactionStart: () => {
          compactorStarted = true;
          throw reachedCompactor;
        },
      }));
      const stop = await pending.then(() => undefined, error => error);
      if (requestError) throw requestError;
      expect(requests).toBe(f.afterWrite ? 2 : 1);
      expect(stop).toBe(retry ? reachedCompactor : controller.signal.reason);
      expect(compactorStarted).toBe(retry);
      if (retry) expect(loadSessionEntry(scope)?.memoryFlush).toEqual({ kind: "succeeded", compactionCount: f.cycle });
    } finally {
      admission.release();
    }
  } finally {
    server.closeAllConnections();
    await closeHttpServer(server);
    setVerbose(false);
    clearMemoryPluginState();
    clearRuntimeConfigSnapshot();
    vi.unstubAllEnvs();
  }
}, 180_000);
