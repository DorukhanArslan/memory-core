// Linux measurement of the released hook. The parent seeds real sessions and reopens
// the files and provenance. Each command is dispatched in a fresh Node process.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";
import { isDeepStrictEqual } from "node:util";

const [root, fixturePath, stage, actor] = process.argv.slice(2);
const fixture = JSON.parse(await fs.readFile(fixturePath, "utf8"));
const workspace = path.join(stage, "workspace");
const memory = path.join(workspace, "memory");
const storePath = path.join(stage, "state", "agents", "main", "sessions", "sessions.json");
const cfg = {
  agents: { defaults: { workspace, userTimezone: fixture.timezone }, entries: { main: { workspace } } },
  hooks: { internal: { enabled: true, entries: { "session-memory": { enabled: true, llmSlug: false } } } },
  logging: { consoleLevel: "silent", file: path.join(stage, "native.log") },
};
Object.assign(process.env, {
  OPENCLAW_STATE_DIR: path.join(stage, "state"), OPENCLAW_HOME: stage,
  OPENCLAW_CONFIG_PATH: path.join(stage, "openclaw.json"), FS_SAFE_NATIVE_MODE: "require", TZ: "UTC",
});

const handlerPath = "dist/bundled/session-memory/handler.js";
const sessionsPath = "dist/session-accessor-D_ODwBZ_.mjs";
const hooksPath = "dist/internal-hooks-ZsVb-CoV.mjs";
const trustPath = "dist/memory-artifact-provenance-DZ7xIz2z.mjs";
const configPath = "dist/plugin-sdk/runtime-config-snapshot.js";
const load = name => import(pathToFileURL(path.join(root, name)).href);
const sha = bytes => createHash("sha256").update(bytes).digest("hex");

async function readHookConfig() {
  const runtime = await load(configPath);
  const effective = await runtime.captureRuntimeConfigAsyncReader()();
  assert.equal(effective.agents.entries.main.workspace, workspace);
  assert.equal(effective.agents.defaults.userTimezone, fixture.timezone);
  assert.equal(effective.hooks.internal.enabled, true);
  assert.deepEqual(effective.hooks.internal.entries["session-memory"], { enabled: true, llmSlug: false });
  return effective;
}

async function waitUntil(check, label, signal) {
  const deadline = Date.now() + 45_000;
  while (Date.now() < deadline) {
    signal?.throwIfAborted();
    if (await check()) return;
    await sleep(20);
  }
  throw Error("Timed out waiting for " + label);
}

async function exists(file) {
  try { await fs.stat(file); return true; }
  catch (err) { if (err.code === "ENOENT") return false; throw err; }
}

async function dispatch(index) {
  const session = fixture.sessions[index];
  const left = fixture.schedule === "concurrent" && index === 0;
  const access = fs.access;
  let paused = false;
  if (left) {
    fs.access = async function (target, ...args) {
      try { return await access(target, ...args); }
      catch (error) {
        if (!paused && error.code === "ENOENT" && path.dirname(target) === memory && target.endsWith(".md")) {
          paused = true;
          await fs.writeFile(path.join(stage, "name-available"), path.basename(target), { flag: "wx" });
          await waitUntil(() => exists(path.join(stage, "resume")), "the competing writer");
        }
        throw error;
      }
    };
  }
  try {
    const hooks = await load(hooksPath);
    const handler = await load(handlerPath);
    const action = session.action ?? fixture.action ?? "reset";
    const context = { agentId: "main", cfg: await readHookConfig(), previousSessionEntry: { sessionId: session.sessionId },
      commandSource: session.source ?? fixture.source, workspaceDir: workspace, storePath };
    hooks.registerInternalHook("command:" + action, handler.default);
    const event = hooks.createInternalHookEvent("command", action, session.sessionKey, context);
    event.timestamp = new Date(fixture.nowMs);
    await hooks.triggerInternalHook(event);
    await handler.flushSessionMemoryWritesForTest();
  } finally {
    fs.access = access;
  }
}

function start(index, trace = false) {
  const args = [process.execPath, fileURLToPath(import.meta.url), root, fixturePath, stage, String(index)];
  if (trace) args.unshift("strace", "-f", "-qq", "-e", "trace=openat2,renameat2", "-o", path.join(stage, "right.trace"));
  const child = spawn(args[0], args.slice(1), { stdio: ["ignore", "ignore", "inherit"] });
  return new Promise((resolve, reject) => {
    child.once("error", reject);
    child.once("exit", (code, signal) => code === 0 ? resolve() : reject(Error("Hook process " + index + " exited: " + (signal ?? code))));
  });
}

const sidecarConflict = /openat2\([^\n]*"\.session-memory\.lock",[^\n]*O_EXCL[^\n]*= -1 EEXIST/;
async function waitDuring(job, observed, label) {
  const controller = new AbortController();
  try {
    await Promise.race([waitUntil(observed, label, controller.signal), job.then(() => {
      throw Error("Hook exited before " + label);
    })]);
  } finally {
    controller.abort();
  }
}

async function collide() {
  assert.equal(fixture.sessions.length, 2);
  const jobs = [start(0)];
  const tracePath = path.join(stage, "right.trace");
  try {
    await waitDuring(jobs[0], () => exists(path.join(stage, "name-available")), "the left filename check");
    jobs.push(start(1, true));
    const conflict = async () => await exists(tracePath) && sidecarConflict.test(await fs.readFile(tracePath, "utf8"));
    await waitDuring(jobs[1], conflict, "the right writer's exclusive-lock EEXIST");
  } finally {
    await fs.writeFile(path.join(stage, "resume"), "");
    await Promise.all(jobs);
  }
  const trace = await fs.readFile(tracePath, "utf8");
  const publication = trace.match(/renameat2\([^\n]*?, "\.fs-safe-[^"]+", [^,]+, "([^"]+\.md)", RENAME_NOREPLACE\)\s+= 0/);
  assert.ok(publication, "No successful exclusive final publication from the competing hook");
  const rawLines = trace.split("\n");
  return {
    overlap: { firstAvailable: await fs.readFile(path.join(stage, "name-available"), "utf8"),
      overlappingLock: { file: ".session-memory.lock", syscall: "openat2", flag: "O_EXCL", errno: "EEXIST" },
      secondPublication: { name: publication[1], syscall: "renameat2", flag: "RENAME_NOREPLACE", result: 0 } },
    kernel: { traceSha256: sha(trace), conflict: rawLines.find(line => sidecarConflict.test(line)),
      publication: rawLines.find(line => line.includes(publication[0])) },
  };
}

async function measure() {
  // These are hashes of selected members of the integrity-pinned published tarball.
  const expected = { [handlerPath]: "365d649e514611c5813bbc4d2939bac802b5bb76a8f3256fece97958059e98df",
    [sessionsPath]: "ca0dd2aba270f6a684d69beef2b308f1799598929c5b709700ae53342de89c63",
    [hooksPath]: "7f46393e30439eac5a23546de1e5d95ed5b0be094022297198e4c509aa7d8ca3",
    [trustPath]: "bb3a4f17b0b1b184b49615e42d97b878ebcf28881de6a5b68c4e447d588c6a99",
    [configPath]: "d240d3f56c916654f72165fb3db60c6c606b4a84f589bc7925013ed6aa4f80ba" };
  for (const [name, digest] of Object.entries(expected)) assert.equal(sha(await fs.readFile(path.join(root, name))), digest);
  const build = JSON.parse(await fs.readFile(path.join(root, "dist/build-info.json"), "utf8"));
  assert.equal(build.commit, "6ea542fd97e2876aa4c871ccc494ed5419a03c5c");
  assert.equal(build.version, "2026.11.10");
  await fs.mkdir(stage, { recursive: true });
  await fs.mkdir(workspace);
  await fs.mkdir(memory);
  await fs.writeFile(process.env.OPENCLAW_CONFIG_PATH, JSON.stringify(cfg), { flag: "wx" });
  const effective = await readHookConfig();
  for (const [relative, content] of Object.entries(fixture.files)) {
    assert.match(relative, /^memory\/[\w.-]+\.md$/);
    await fs.writeFile(path.join(workspace, relative), content, { flag: "wx" });
  }
  const sessions = await load(sessionsPath);
  const stored = [];
  for (const {sessionKey, sessionId, events} of fixture.sessions) {
    const scope = { agentId: "main", sessionId, sessionKey, storePath };
    const result = await sessions.createSessionEntryWithTranscript(scope, async () => ({
      ok: true, entry: { sessionId, updatedAt: fixture.nowMs }, transcriptEvents: events,
    }), { cwd: workspace });
    assert.equal(result.ok, true);
    const persisted = sessions.loadTranscriptEventsSync(scope);
    assert.ok(isDeepStrictEqual(persisted, events), "Seeded transcript differs on read-back");
    stored.push({ sessionId, eventCount: persisted.length });
  }
  let collision = {};
  if (fixture.schedule === "concurrent") collision = await collide();
  else {
    assert.equal(fixture.schedule, "sequential");
    for (const [index] of fixture.sessions.entries()) await start(index);
  }
  const files = {};
  for (const name of (await fs.readdir(memory)).sort()) {
    if (name.endsWith(".md")) files["memory/" + name] = (await fs.readFile(path.join(memory, name))).toString("hex");
  }
  const rows = await (await load(trustPath)).n({ workspaceDir: workspace });
  const provenance = Object.fromEntries(rows.map(row => [row.relativePath, row.provenance]));
  assert.equal(Object.keys(provenance).length, rows.length);
  return { files, provenance, stored, ...collision,
    config: { reader: "captureRuntimeConfigAsyncReader", agent: Object.keys(effective.agents.entries),
      timezone: effective.agents.defaults.userTimezone, hook: effective.hooks.internal.entries["session-memory"] },
    build: { version: build.version, commit: build.commit,
    compiledSha256: expected, nodeVersion: process.version, nodeSha256: sha(await fs.readFile(process.execPath)) } };
}

if (actor === undefined) console.log(JSON.stringify(await measure()));
else await dispatch(Number(actor));
