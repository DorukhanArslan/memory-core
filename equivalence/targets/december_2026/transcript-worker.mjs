// Worker threads evaluate Date independently. Freeze only Date and record the release modules they load.
import fs from "node:fs";
import { mock } from "node:test";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { registerHooks } from "node:module";
import { createHash } from "node:crypto";
import { isMainThread, threadId } from "node:worker_threads";

if (!isMainThread && process.env.DEC3_TRANSCRIPT_TRACES) {
  if (process.env.DEC3_TRANSCRIPT_NOW_MS !== undefined) {
    const now = Number(process.env.DEC3_TRANSCRIPT_NOW_MS);
    if (!Number.isSafeInteger(now)) throw Error("Expected a literal transcript clock");
    mock.timers.enable({apis: ["Date"], now});
  }
  const packages = fs.realpathSync(process.env.DEC3_TRANSCRIPT_PACKAGES);
  const file = path.join(process.env.DEC3_TRANSCRIPT_TRACES, `worker-${process.pid}-${threadId}.jsonl`);
  const append = row => fs.appendFileSync(file, JSON.stringify(row) + "\n");
  const seen = new Set();
  append({kind: "worker", threadId, pid: process.pid, argv: process.argv, nowMs: Date.now()});
  registerHooks({load(url, context, next) {
    if (url.startsWith("file:")) {
      const name = fs.realpathSync(fileURLToPath(url));
      if (!name.startsWith(packages + path.sep)) throw Error("Release worker loaded an unbound path: " + name);
      if (!seen.has(name)) {
        seen.add(name);
        append({path: path.relative(packages, name), sha256: createHash("sha256").update(fs.readFileSync(name)).digest("hex")});
      }
    }
    return next(url, context);
  }});
}
