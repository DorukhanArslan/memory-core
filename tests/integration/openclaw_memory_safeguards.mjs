// The Python tests pass the same inputs and check the same outputs for both runtimes.
import assert from "node:assert/strict";
import { AsyncLocalStorage } from "node:async_hooks";
import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [scenario, root] = process.argv.slice(2);
let input = "";
for await (const chunk of process.stdin) input += chunk;
const data = JSON.parse(input);
const load = name => import(pathToFileURL(path.resolve(name)));
const extension = name => load("extensions/memory-core/src/" + name + ".ts");

async function writeMemory() {
  const { commitMemoryContent, hashMemoryContent, MemoryWriteConflictError } =
    await extension("short-term-promotion-memory-write");
  const filePath = path.join(root, "MEMORY.md");
  const commit = () => commitMemoryContent({
    filePath, tempPrefix: ".promotion", expectedContent: data.original,
    expectedHash: hashMemoryContent(data.original), content: data.replacement,
    allowInPlaceFallback: true,
  });
  if (scenario === "stale-write") {
    await assert.rejects(commit(), MemoryWriteConflictError);
    return MemoryWriteConflictError.name;
  }
  const rename = fs.rename;
  const open = fs.open;
  let partial;
  // Refuse only publication to our target, then interrupt its real in-place write.
  fs.rename = async (source, destination) => {
    if (destination !== filePath) return rename(source, destination);
    throw Object.assign(new Error("rename refused"), {code: "EACCES"});
  };
  fs.open = async (...args) => {
    const handle = await open(...args);
    if (args[0] === filePath && args[1] === "r+") {
      handle.writeFile = async buffer => {
        assert.equal(partial, undefined);
        await handle.write(Buffer.from(buffer).subarray(0, Buffer.byteLength(data.partial)));
        partial = await fs.readFile(filePath, "utf8");
        throw Object.assign(new Error("interrupted in-place write"), {code: "EFBIG"});
      };
    }
    return handle;
  };
  try {
    await assert.rejects(commit(), {code: "EFBIG"});
  } finally {
    fs.rename = rename;
    fs.open = open;
  }
  const restored = (await fs.readFile(filePath)).toString("hex");
  const files = (await fs.readdir(root)).sort();
  await commit();
  return {partial, restored, files};
}

async function isolation() {
  const { getMemorySearchManager } = await extension("memory/index");
  const entries = Object.fromEntries(data.owners.map(owner => [owner, {
    workspace: path.join(root, "subjects", owner),
  }]));
  const cfg = {
    agents: {defaults: {workspace: root}, entries},
    plugins: {enabled: false},
    memory: {backend: "builtin", search: {provider: "none", rememberAcrossConversations: false,
      store: {vector: {enabled: false}}, sync: {watch: false, onSearch: false, onSessionStart: false}}},
  };
  const managers = new Map();
  async function acquire() {
    for (const agentId of data.owners) {
      const {manager, error} = await getMemorySearchManager({
        cfg, agentId, runInBackgroundContext: AsyncLocalStorage.snapshot(),
      });
      assert.ok(manager, error);
      managers.set(agentId, manager);
    }
  }
  async function close() {
    for (const manager of managers.values()) await manager.close();
    managers.clear();
  }
  async function snapshot() {
    const rows = {};
    for (const [owner, manager] of managers) {
      const hits = [];
      for (const query of data.queries) {
        const found = await manager.search(query, {minScore: 0, maxResults: 5});
        hits.push(found.map(row => row.snippet));
      }
      const {status, text} = await manager.readFile({relPath: data.day});
      rows[owner] = {status, read: text, hits};
    }
    return rows;
  }
  try {
    await acquire();
    for (const manager of managers.values()) await manager.sync({force: true, reason: "manual"});
    await assert.rejects(managers.get("alice").readFile({relPath: path.join(entries.bob.workspace, data.day)}),
      {code: "MEMORY_PATH_NOT_ALLOWED"});
    const initial = await snapshot();
    await fs.writeFile(path.join(entries.alice.workspace, data.day), data.updated);
    await managers.get("alice").sync({force: true, reason: "manual"});
    const updated = await snapshot();
    await fs.unlink(path.join(entries.alice.workspace, data.day));
    await managers.get("alice").sync({force: true, reason: "manual"});
    await close();
    await acquire();
    return [initial, updated, await snapshot()];
  } finally {
    await close();
  }
}

async function redaction() {
  const { registerSecretValueForRedaction } = await load("src/logging/secret-redaction-registry.ts");
  const { redactSensitiveText } = await load("src/logging/redact.ts");
  registerSecretValueForRedaction(data.secret);
  return data.texts.map(text => redactSensitiveText(text, {mode: "off"}));
}

async function flushWrite() {
  const { projectMemoryFlushTools } = await load("src/agents/agent-tools.memory-flush.ts");
  const { createWriteTool } = await load("src/agents/sessions/tools/index.ts");
  const [writer] = projectMemoryFlushTools([createWriteTool(root)], {root, relativePath: data.day});
  let receipt;
  try {
    receipt = await writer.execute("save", {path: data.day, content: data.content});
  } catch (error) {
    return error.message;
  }
  assert.equal(receipt.details.changed, true);
  return "appended";
}

const cases = {
  "stale-write": writeMemory, "interrupted-write": writeMemory, "flush-write": flushWrite,
  isolation, redaction,
};
process.stdout.write(JSON.stringify(await cases[scenario]()));
