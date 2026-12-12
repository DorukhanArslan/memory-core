import fs from "node:fs/promises";
import path from "node:path";
import { expect, it, vi } from "vitest";
import { readCronJobScratchState } from "../cron/scratch-store.js";
import { loadCronJobsStore, resolveCronJobsStorePathFromConfig, saveCronJobsStore } from "../cron/store.js";
import { closeOpenClawStateDatabaseAsync } from "../state/openclaw-state-db.js";
import { retireHeartbeatWithDoctor } from "./doctor-heartbeat-retirement.js";

it("reads the migrated monitor and task from the cron store", async () => {
  const root = process.env.HEARTBEAT_CASE_DIR!;
  const f = JSON.parse(await fs.readFile(path.join(root, "case.json"), "utf8"));
  const workspace = path.join(root, "workspace");
  vi.stubEnv("OPENCLAW_STATE_DIR", path.join(root, "state"));
  vi.spyOn(Date, "now").mockReturnValue(f.now);
  try {
    const cfg = { agents: { defaults: { heartbeat: { every: f.minutes + "m" } }, entries: { main: { workspace } } } };
    const retired = await retireHeartbeatWithDoctor(cfg);
    const storePath = resolveCronJobsStorePathFromConfig(retired);
    const jobs = (await loadCronJobsStore(storePath)).jobs;
    const task = jobs.find(job => job.name === f.task);
    const monitor = jobs.find(job => job.id !== task?.id);
    expect(task && monitor).toBeTruthy();
    const scratch = readCronJobScratchState(storePath, monitor!.id).scratch;
    const rerun = await retireHeartbeatWithDoctor(retired);
    const reopened = (await loadCronJobsStore(resolveCronJobsStorePathFromConfig(rerun))).jobs;
    expect(reopened).toEqual(jobs);
    expect(readCronJobScratchState(storePath, monitor!.id).scratch).toEqual(scratch);
    const pending = jobs.map(job => job.id === monitor!.id ? {...job, state: {
      ...job.state, queuedAtMs: f.now + 1, nextRunAtMs: f.now + 1,
    }} : job);
    await saveCronJobsStore(storePath, {version: 1, jobs: pending});
    await retireHeartbeatWithDoctor(retired);
    expect((await loadCronJobsStore(storePath)).jobs).toEqual(pending);
    const edited = jobs.map(job => {
      const copy = structuredClone(job);
      copy.name = "Edited " + copy.name;
      copy.enabled = false;
      delete copy.state.nextRunAtMs;
      return copy;
    });
    await saveCronJobsStore(storePath, { version: 1, jobs: edited });
    await retireHeartbeatWithDoctor(cfg);
    expect((await loadCronJobsStore(storePath)).jobs).toEqual(edited);
    await saveCronJobsStore(storePath, { version: 1, jobs: [] });
    await retireHeartbeatWithDoctor(cfg);
    expect((await loadCronJobsStore(storePath)).jobs).toEqual([]);
    await fs.writeFile(path.join(root, "openclaw.json"), JSON.stringify({ task, monitor, scratch }, null, 2));
  } finally {
    await closeOpenClawStateDatabaseAsync();
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  }
}, 120_000);
