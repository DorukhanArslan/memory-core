import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { withSessionTurn } from "../../sessions/session-controller.admission.js";
import { recoverEmbeddedRunOverflow } from "./run/overflow-context-recovery.js";
import { makeAttemptResult } from "./run.overflow-compaction.fixture.js";

it("settles interrupted source work before admitting the surviving foreground turns", async () => {
  const root = process.env.FOREGROUND_CASE_DIR!;
  const params = {agentId: "main", sessionKey: "agent:main:main", sessionId: "orchard",
    storePath: path.join(root, "sessions.json")};
  const log: string[] = [];
  const entered = Promise.withResolvers<void>();
  const noticed = Promise.withResolvers<void>();
  const release = Promise.withResolvers<void>();
  const owner = new AbortController();
  const abandoned = new AbortController();
  const current = withSessionTurn({...params, abortSignal: owner.signal}, async (_,signal) => {
    log.push("owner started");
    entered.resolve();
    await new Promise<void>(resolve => signal.addEventListener("abort", () => resolve(), {once: true}));
    noticed.resolve();
    await release.promise;
    log.push("owner settled");
  });
  const collect = (operation: Promise<unknown>) => operation.then(() => undefined, () => undefined);
  const ended = collect(current);
  await entered.promise;
  const enqueue = (name: string, signal?: AbortSignal) => collect(
    withSessionTurn({...params, abortSignal: signal}, async () => {log.push(name);}));
  const followers = [enqueue("first"), enqueue("withdrawn", abandoned.signal), enqueue("second")];
  abandoned.abort();
  owner.abort();
  await noticed.promise;
  const beforeRelease = [...log];
  release.resolve();
  await Promise.all([ended, ...followers]);
  await enqueue("after reopen");
  await fs.writeFile(path.join(root, "queue.json"), JSON.stringify({beforeRelease, log}));
});

it("compares provider overflow admission and retry after an in-attempt compaction", async () => {
  const root = process.env.FOREGROUND_CASE_DIR!;
  const cases = JSON.parse(await fs.readFile(path.join(root, "overflow.json"), "utf8"));
  const results = [];
  for (const [name, row] of Object.entries(cases)) {
    let retry = 0;
    const state = {overflowCompactionAttempts: 0};
    const selected = row.assistant ? {message: row.assistant, classification: row.classification ?? null} : undefined;
    const out = await recoverEmbeddedRunOverflow({
      attempt: makeAttemptResult({}), aborted: row.aborted === true, signalOwnedInterruption: row.interrupted === true,
      promptError: row.error, assistantErrorText: row.assistantError, assistantOverflowCandidate: selected,
      genericCompactionRecoveryAllowed: true, contextTokenBudget: 8192, attemptCompactionCount: 1,
      state, assertRecoveryActive() {}, markOwnedTranscriptRetry() {retry++;},
      prepareCurrentTranscriptRetry() {throw new Error("Unexpected continuation");},
      getActiveSession: () => ({file:"fixture"}),
      modelSelection: {provider: "openai", model: "fixture"}, runParams: {runId:name, sessionId: "orchard"},
    });
    results.push([name, out.action, retry, state.overflowCompactionAttempts]);
  }
  await fs.writeFile(path.join(root, "overflow-native.json"), JSON.stringify(results));
});
