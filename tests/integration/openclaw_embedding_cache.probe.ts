import fs from "node:fs/promises";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { decodeMemoryEmbedding, encodeMemoryEmbedding } from "openclaw/plugin-sdk/memory-core-host-engine-storage";
import { expect, it } from "vitest";
import { withEmbeddingHttpFixture } from "./embedding-http.test-support.js";
import { keepPublishedCacheDuplicates } from "./manager-cache-retention.test-support.js";
import { closeCompatibleIndexManagers } from "./manager-compatible-index.test-support.js";

it("reopens an index with the same model, a wrong-size cache entry, and a different model", async () => {
  keepPublishedCacheDuplicates();
  const root = process.env.EMBEDDING_CASE_DIR!;
  const steps = JSON.parse(await fs.readFile(path.join(root, "steps.json"), "utf8"));
  const observed = [];
  await withEmbeddingHttpFixture("paired-model-cache-", async ({workspace, baseUrl, configure, requests, open}) => {
    await fs.mkdir(workspace, {recursive: true});
    await fs.writeFile(path.join(workspace, "MEMORY.md"), "Alpha memory.\n");
    let databasePath: string | undefined;
    for (const step of steps) {
      if (step.wrongSize) {
        using db = new DatabaseSync(databasePath!);
        expect(db.prepare("UPDATE memory_embedding_cache SET dims=4, embedding=? WHERE model=?")
          .run(encodeMemoryEmbedding([1, 0, 0, 0]), step.model).changes).toEqual(1);
      }
      configure({memory: {search: {provider: "openai-compatible", model: step.model,
        outputDimensionality: 3, fallback: "none", remote: { baseUrl }, sources: ["memory"],
        cache: {enabled: true}, store: {vector: {enabled: false}}}}});
      const {manager, sync} = await open();
      await sync({reason: "cli", force: true});
      databasePath = manager.status().dbPath;
      await closeCompatibleIndexManagers();
      using db = new DatabaseSync(databasePath!, {readOnly: true});
      const cached = db.prepare("SELECT dims,embedding FROM memory_embedding_cache WHERE model=?").get(step.model)!;
      observed.push({calls: requests.length, dims: cached.dims,
        vector: decodeMemoryEmbedding(cached.embedding as Uint8Array),
        paths: db.prepare("SELECT path FROM memory_index_chunks ORDER BY path").all().map(r => r.path)});
    }
  });
  await fs.writeFile(path.join(root,"observed.json"),JSON.stringify(observed));
}, 150_000);
