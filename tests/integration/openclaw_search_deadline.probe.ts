import fs from "node:fs/promises";
import path from "node:path";
import { expect, it, vi } from "vitest";
import { resetMemoryToolMockState, setMemorySearchImpl } from "./memory-tool-manager.test-mocks.js";
import { createMemorySearchToolOrThrow } from "./tools.test-helpers.js";

function hit(path: string, source: "memory" | "sessions" = "memory") {
  return { path, source, startLine: 1, endLine: 1, score: 0.9, snippet: "Captured evidence." };
}
function projection(result) {
  const fields = ["error", "warning", "timedOut", "partial", "timeoutMs", "mode", "unavailable"];
  return { ...Object.fromEntries(fields.filter(key => key in result).map(key => [key, result[key]])),
    hits: result.results.map(hit => [hit.source, hit.path, hit.snippet]) };
}

it("publishes only the memory hits available at the deadline and allows a retry", async () => {
  const outputs = [];
  for (const partial of [false, true]) {
    resetMemoryToolMockState();
    const entered = Promise.withResolvers<void>();
    const release = Promise.withResolvers<void>();
    vi.useFakeTimers();
    try {
      const tool = createMemorySearchToolOrThrow({config: {
        agents: {entries: {main: {}}}, memory: { citations: "off" },
      }});
      let signal: AbortSignal | undefined;
      setMemorySearchImpl(async opts => {
        signal = opts?.signal;
        if (partial) {
          const callback = opts as { onPartialResults: (rows: ReturnType<typeof hit>[]) => void };
          callback.onPartialResults([hit("memory/captured.md"), hit("sessions/private", "sessions")]);
        }
        entered.resolve();
        await release.promise;
        return [hit("memory/late.md")];
      });
      const result = tool.execute("deadline", { query: "captured", corpus: "memory" });
      await entered.promise;
      await vi.advanceTimersByTimeAsync(29_999);
      expect(signal?.aborted).toBe(false);
      await vi.advanceTimersByTimeAsync(1);
      const timed = projection((await result).details);
      expect(signal?.aborted).toBe(true);
      release.resolve();
      setMemorySearchImpl(async () => [hit("memory/retry.md")]);
      const retry = projection((await tool.execute("retry", {query: "captured", corpus: "memory"})).details);
      outputs.push({timed, retry});
    } finally {
      release.resolve();
      vi.useRealTimers();
    }
  }
  await fs.writeFile(path.join(process.env.SEARCH_CASE_DIR!, "search.json"), JSON.stringify(outputs));
}, 120_000);

it("retains an ordinary provider error for one elapsed minute across settings changes", async () => {
  resetMemoryToolMockState();
  vi.useFakeTimers();
  const results = [];
  let attempts = 0;
  try {
    setMemorySearchImpl(async () => {
      if (++attempts === 1) throw new Error("provider unavailable");
      return [hit("memory/recovered.md")];
    });
    const tool = (agentId: string, citations: "on" | "off") => createMemorySearchToolOrThrow({
      agentId, config: { agents: { entries: { main: {}, other: {} } }, memory: { citations } },
    });
    const search = async (t: ReturnType<typeof tool>) => {
      const result = (await t.execute("retry", { query: "captured", corpus: "memory" })).details;
      results.push({ error: result.error ?? null, paths: result.results.map(hit => hit.path), attempts });
    };
    await search(tool("main", "off"));
    const changed = tool("main", "on");
    await search(changed);
    await search(tool("other", "off"));
    vi.setSystemTime(new Date(Date.now() + 24 * 60 * 60 * 1000));
    await vi.advanceTimersByTimeAsync(59_999);
    await search(changed);
    await vi.advanceTimersByTimeAsync(1);
    await search(changed);
  } finally {
    vi.useRealTimers();
  }
  await fs.writeFile(path.join(process.env.SEARCH_CASE_DIR!, "provider.json"), JSON.stringify(results));
});
