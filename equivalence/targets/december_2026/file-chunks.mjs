import { createHash } from "node:crypto";
import { gzipSync } from "node:zlib";

const sha256 = data => createHash("sha256").update(data).digest("hex");

export function fileRecord(data, chunks) {
  const keys = [];
  for (let offset = 0; offset < data.length; offset += 65536) {
    const piece = data.subarray(offset, offset + 65536), key = sha256(piece);
    if (!Object.hasOwn(chunks, key)) chunks[key] = gzipSync(piece).toString("base64");
    keys.push(key);
  }
  return {size: data.length, sha256: sha256(data), chunks: keys};
}
