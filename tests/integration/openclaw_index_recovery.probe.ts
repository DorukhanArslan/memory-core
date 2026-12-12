import { spawnSync } from "node:child_process";
import fs from "node:fs/promises";
import path from "node:path";
import { resolveRuntimeWorkerArgv, resolveRuntimeWorkerUrl } from "openclaw/plugin-sdk/process-runtime";
import { expect, it } from "vitest";
import { memoryPublicationCrashEntrypoint } from "./manager-publication-crash-entrypoint.test-support.js";
import { createPublication, publicationReplacement } from "./manager-publication-fixture.test-support.js";

const command = text => ({type: "source.replace.group", input: publicationReplacement(text)});
function read(db) {
  return {revision: db.prepare("SELECT revision FROM memory_index_state WHERE id=1").get().revision,
    rows: db.prepare("SELECT path,text FROM memory_index_chunks ORDER BY path,start_line").all()
      .map(row => [row.path, row.text])};
}
it("rejects one commit, crashes before the next and recovers both source replacements", async () => {
  const root = process.env.RECOVERY_CASE_DIR!;
  const filename = path.join(root, "native.sqlite");
  const observed = {};
  {
    using writer = createPublication({filename, ftsEnabled: true});
    writer.expectResult(command("original"), {ok: true});
    observed.initial = read(writer.db);
    writer.admission.denied = true;
    writer.expectResult(command("discarded"), {ok: false, error: {message: "publication authority revoked"}});
    observed.revoked = read(writer.db);
  }
  const child = spawnSync(process.execPath, [
    ...resolveRuntimeWorkerArgv(resolveRuntimeWorkerUrl(memoryPublicationCrashEntrypoint)),
    filename, JSON.stringify(publicationReplacement("discarded")),
  ], {env: {...process.env, TMPDIR: root, NODE_DISABLE_COMPILE_CACHE: "1"}, encoding: "utf8", timeout: 30_000});
  expect(child.error, child.stderr).toBeUndefined();
  expect(child.signal, child.stderr).toBe("SIGKILL");
  const staged = JSON.parse(child.stdout);
  expect(staged.inTransaction).toBe(true);
  observed.inTransaction = {revision: staged.revision, rows: staged.chunks.map(row => [row.path, row.text])};
  using retry = createPublication({filename, initialize: false});
  observed.reopened = read(retry.db);
  retry.expectResult(command("replacement"), {ok: true});
  observed.retry = read(retry.db);
  await fs.writeFile(path.join(root, "reference.json"), JSON.stringify(observed));
}, 90_000);
