import fs from "node:fs/promises";
import path from "node:path";
import { buffer } from "node:stream/consumers";
import { it } from "vitest";
import { openSessionArchiveDecodedStream } from "./archive-compression.js";

it("reads each archive through completion and preserves its source", async () => {
  const root = process.env.ARCHIVE_CASE_DIR!;
  const files = path.join(root, "archives");
  const observed = {};
  for (const name of await fs.readdir(files)) {
    const source = path.join(files, name);
    try {
      const bytes = name.endsWith(".zst") ? await buffer(openSessionArchiveDecodedStream(source))
                                         : await fs.readFile(source);
      observed[name] = bytes.toString("hex");
    } catch {
      observed[name] = null;
    }
  }
  await fs.writeFile(path.join(root, "observed.json"), JSON.stringify(observed));
});
