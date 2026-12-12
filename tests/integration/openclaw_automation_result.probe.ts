import fs from "node:fs/promises";
import path from "node:path";
import { createCronRegressionState, createDefaultIsolatedRunner } from "../../../test/helpers/cron/service-regression-fixtures.js";
import { applyJobResult } from "../service/timer-outcomes.js";
import { describe, it, vi } from "vitest";
import { createAutomationResultRecorder } from "../../infra/agent-run-registry.automation.js";
import { makeIsolatedAgentJobFixture, makeIsolatedAgentParamsFixture } from "./job-fixtures.js";
import { setupRunCronIsolatedAgentTurnSuite } from "./run.suite-helpers.js";
import * as h from "./run.test-harness.js";

const root = process.env.DELIVERY_CASE_DIR!;
const cases = JSON.parse(await fs.readFile(path.join(root, "cases.json"), "utf8"));
const run = await h.loadRunCronIsolatedAgentTurn();

describe("delivery for an ordinary session job", () => {
  setupRunCronIsolatedAgentTurnSuite();
  it.each(cases)("observes $name", async row => {
    const { resolveCronPayloadOutcome } = await vi.importActual<typeof import("./helpers.js")>("./helpers.js");
    h.resolveCronPayloadOutcomeMock.mockImplementation(resolveCronPayloadOutcome);
    h.mockRunCronFallbackPassthrough();
    h.dispatchCronDeliveryMock.mockImplementation(async params => ({
      delivered: row.delivered, deliveryAttempted: row.delivered || Boolean(params.skipDelivery),
      deliverySuppressionReason: params.skipDelivery,
      summary: params.summary, outputText: params.outputText, deliveryPayloads: params.deliveryPayloads,
    }));
    h.resolveCronDeliveryPlanMock.mockReturnValue({requested: true, mode: "announce"});
    h.runEmbeddedAgentMock.mockImplementationOnce(async ({runId}) => {
      if (row.result) createAutomationResultRecorder(runId, "test-job")(row.result);
      return { payloads: [{text: row.text}], meta: {agentMeta: {}, ...row.meta} };
    });
    const key = "agent:main:main";
    const prior = {outcome: "progress", summary: "Earlier result.", atMs: row.start - 10};
    const job = makeIsolatedAgentJobFixture({agentId: "main", enabled: true, createdAtMs: row.start - 20,
      updatedAtMs: row.start - 10, sessionKey: key, sessionTarget: "session:" + key, wakeMode: "now",
      schedule: {kind: "every", everyMs: 3_600_000, anchorMs: row.start},
      delivery: {mode: "announce"}, state: {nextRunAtMs: row.start, lastMeaningfulResult: prior}});
    const result = await run(makeIsolatedAgentParamsFixture({job, sessionKey: key}));
    const state = createCronRegressionState({storePath: path.join(root, "cron.json"), nowMs: () => row.start + 10,
      runIsolatedAgentJob: createDefaultIsolatedRunner()});
    applyJobResult(state, job, {...result, startedAt: row.start, endedAt: row.start + 10},
      {deferredNotifications: []});
    const delivery = h.dispatchCronDeliveryMock.mock.lastCall?.[0];
    if (!delivery) throw new Error("Did not reach delivery");
    await fs.writeFile(path.join(root, row.name + ".json"), JSON.stringify({
      status: result.status, summary: result.summary ?? null, result: result.result ?? null,
      skipDelivery: delivery.skipDelivery ?? null, saved: job.state.lastMeaningfulResult, savedDelivery: job.state.lastDeliveryStatus,
      deliveryError: job.state.lastDeliveryError ?? null, suppression: job.state.deliverySuppressionReason ?? null,
      runError: job.state.lastError ?? null,
    }));
  });
});
