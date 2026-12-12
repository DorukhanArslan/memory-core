import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import { createCronRegressionState, createDefaultIsolatedRunner } from "../../test/helpers/cron/service-regression-fixtures.js";
import { captureOpenClawStateWorkerContext } from "../state/openclaw-state-worker-context.js";
import { finishCronRun } from "./service/run-history.js";
import { maintainCronRunHistory } from "./store/run-history.js";
import { readCronRunHistoryPageForTests } from "./run-history.test-support.js";

it("reads independent retained terminal outcomes before and after history maintenance", async () => {
  const root = process.env.JOB_HISTORY_CASE_DIR!;
  const f = JSON.parse(await fs.readFile(path.join(root, "history.json"), "utf8"));
  const state = createCronRegressionState({storePath: path.join(root, "native-cron"),
    nowMs: () => f.start, runIsolatedAgentJob: createDefaultIsolatedRunner()});
  const query = (limit = 50, offset = 0) => readCronRunHistoryPageForTests({
    storeKey:state.deps.storeKey, jobId:f.job, agentId:"main", limit, offset}).entries.map(row =>
      Object.fromEntries(f.fields.filter(key => row[key] !== undefined).map(key => [key,row[key]])));
  for (const [i, step] of f.steps.entries()) {
    const start = f.start + i * f.interval;
    const event = {action:"finished", jobId:f.job, status:step.ok ? "ok" : "error", summary:step.summary,
      result:step.result ?? undefined, error:step.ok ? undefined : step.summary, sessionKey:f.key,
      runAtMs:start, durationMs:step.duration, delivered:step.delivered,
      deliveryStatus:step.delivered ? "delivered" : "not-delivered",
      deliveryError:step.ok ? undefined : step.summary, deliverySuppressionReason:step.skip ?? undefined};
    const outcome = {event, job:{id:f.job,agentId:"main"}, taskRunId:"run-"+i};
    await finishCronRun(state,outcome);
    await finishCronRun(state,outcome);
  }
  const before = query(), page = query(1,1);
  const realNow = Date.now;
  const now = f.start + 7 * 86400000 + f.steps[0].duration;
  try {
    Date.now = () => now;
    await maintainCronRunHistory(captureOpenClawStateWorkerContext(), () => {});
  } finally {Date.now = realNow;}
  await fs.writeFile(path.join(root,"native.json"),JSON.stringify({before,page,after:query()}));
}, 90_000);
