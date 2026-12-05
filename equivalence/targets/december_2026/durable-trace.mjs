// Bind each ordinary Node process to its genuine parent and the files it actually loads.
// Worker threads use the separate release/clock observer from transcript-worker.mjs.
import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { registerHooks } from "node:module";
import { fileURLToPath } from "node:url";
import { isMainThread } from "node:worker_threads";

if (isMainThread && process.env.DEC3_TRANSCRIPT_TRACES) {
  const packages = fs.realpathSync(process.env.DEC3_TRANSCRIPT_PACKAGES);
  const repository = fileURLToPath(new URL("../../../", import.meta.url)).replace(/\/$/, "");
  const trace = path.join(process.env.DEC3_TRANSCRIPT_TRACES, `process-${process.pid}.jsonl`);
  const append = row => fs.appendFileSync(trace, JSON.stringify(row) + "\n");
  append({pid: process.pid, ppid: process.ppid, isMainThread: true});
  const seen = new Set();
  registerHooks({load(url, context, next) {
    if (url.startsWith("file:")) {
      const file = fs.realpathSync(fileURLToPath(url));
      const kind = file.startsWith(packages + path.sep) ? "package" :
        file.startsWith(repository + path.sep) ? "local" : undefined;
      if (!kind) throw Error("Durable session process loaded an unbound module: " + file);
      if (!seen.has(file)) {
        seen.add(file);
        append({kind, path: path.relative(kind === "package" ? packages : repository, file),
          sha256: createHash("sha256").update(fs.readFileSync(file)).digest("hex")});
      }
    } else if (!url.startsWith("node:")) throw Error("Unexpected module URL: " + url);
    return next(url, context);
  }});
}
