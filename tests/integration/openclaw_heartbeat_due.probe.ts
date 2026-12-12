import fs from "node:fs/promises";
import path from "node:path";
import { expect, it, vi } from "vitest";
import { retireHeartbeatWithDoctor } from "../commands/doctor-heartbeat-retirement.js";
import { closeOpenClawStateDatabaseAsync } from "../state/openclaw-state-db.js";
import { CronService } from "./service.js";
import { cronTestDeps } from "./service.fixture-builders.test-support.js";
import type { CronStoredJob } from "./types.js";
import { loadCronJobsStore, resolveCronJobsStorePathFromConfig } from "./store.js";

it("reserves one owner-session task and advances its next slot", async () => {
  const root = process.env.DUE_CASE_DIR!;
  const workspace = path.join(root, "workspace");
  const f = JSON.parse(await fs.readFile(path.join(root, "case.json"), "utf8"));
  let now = f.now;
  vi.stubEnv("OPENCLAW_STATE_DIR", path.join(root, "state"));
  vi.spyOn(Date, "now").mockImplementation(() => now);
  const cfg = { agents: { defaults: { heartbeat: { every: "30m" } }, entries: { main: { workspace } } } };
  let service: CronService | undefined;
  try {
    const retired = await retireHeartbeatWithDoctor(cfg);
    const storePath = resolveCronJobsStorePathFromConfig(retired);
    const task = (await loadCronJobsStore(storePath)).jobs.find(job => job.name === "inbox")!;
    const id = task.id;
    const entered = Promise.withResolvers<void>();
    const release = Promise.withResolvers<void>();
    const calls: string[] = [];
    const execute = async (job: CronStoredJob, message: string) => {
      calls.push(job.sessionKey + " " + message);
      entered.resolve();
      await release.promise;
      return { status: "ok" as const };
    };
    service = new CronService(cronTestDeps({
      storePath, nowMs: () => now, cronEnabled: false,
      runIsolatedAgentJob: async ({job, message}) => execute(job, message),
      runSessionEvent: async ({job, text}) => execute(job, text),
    }));
    const before = await service.run(id, "due");
    now += 1;
    const first = service.run(id, "due");
    try {
      await Promise.race([entered.promise, first.then(result => { throw Error("Job did not start: " + JSON.stringify(result)); })]);
      const duplicate = await service.run(id, "due");
      release.resolve();
      expect(await first).toMatchObject({ok:true, ran:true});
      const after = await service.run(id, "due");
      const row = (await loadCronJobsStore(storePath)).jobs.find(job => job.id === id)!;
      expect(before).toHaveProperty("reason");
      expect(duplicate).toHaveProperty("reason");
      expect(after).toHaveProperty("reason");
      await fs.writeFile(path.join(root, "native.json"), JSON.stringify({
        calls, before: "reason" in before && before.reason, duplicate: "reason" in duplicate && duplicate.reason,
        after: "reason" in after && after.reason,
        last: row.state.lastRunAtMs, next: row.state.nextRunAtMs, status: row.state.lastStatus,
      }));
    } finally {
      release.resolve();
      await first;
    }
  } finally {
    service?.stop();
    await service?.waitForIdle();
    await closeOpenClawStateDatabaseAsync();
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  }
}, 120_000);
