import fs from "node:fs/promises";
import path from "node:path";
import { it, vi } from "vitest";
import { buildSessionStartupContextPrelude } from "../../../auto-reply/reply/startup-context.js";
import { replaceTranscriptEvents } from "../../../config/sessions/session-accessor.sqlite-transcript-write.test-support.js";
import { createInternalHookEvent } from "../../internal-hooks.js";
import handler, { flushSessionMemoryWritesForTest } from "./handler.js";

it("reads only durable session memory after reset", async () => {
  const dir = process.env.RESET_CASE_DIR!;
  const { now, cases, messages } = JSON.parse(await fs.readFile(path.join(dir, "cases.json"), "utf8"));
  const result: Record<string, unknown> = {};
  vi.stubEnv("OPENCLAW_STATE_DIR", path.join(dir, "state"));
  vi.spyOn(Date, "now").mockReturnValue(now);
  try {
    for (const [label, command, sessionKey, incognito] of cases) {
      const workspaceDir = path.join(dir, "native", label);
      await fs.mkdir(workspaceDir, { recursive: true });
      const storePath = path.join(workspaceDir, "sessions.json");
      const cfg = { agents: { defaults: { workspace: workspaceDir, userTimezone: "UTC" } }, session: { store: storePath } };
      // A private session hands the reset hook its in-memory excerpt. The public control uses its real store.
      if (label === "public") {
        const events = messages.map((message, i) => ({
          type: "message", id: String(i + 1), parentId: i === 0 ? null : String(i), message,
        }));
        await replaceTranscriptEvents({ agentId: "main", sessionId: "old", sessionKey, storePath }, events);
      }
      const event = createInternalHookEvent("command", command, sessionKey, {
        agentId: "main", cfg, workspaceDir, previousSessionEntry: { sessionId: "old", incognito },
        commandSource: "webchat",
        ...(label === "public" ? {} : { previousSessionMemory: { status: "available", originClass: "agent",
          content: messages.map(m => m.role + ": " + JSON.stringify(m.content)).join("\n") } }),
      });
      event.timestamp = new Date(now);
      await handler(event);
      await flushSessionMemoryWritesForTest();
      const folder = path.join(workspaceDir, "memory");
      const names = await fs.readdir(folder).catch(error => {
        if (error.code === "ENOENT") return [];
        throw error;
      });
      const files: Record<string, string> = {};
      for (const name of names.filter(name => name.endsWith(".md"))) {
        files[name] = await fs.readFile(path.join(folder, name), "utf8");
      }
      result[label] = { files, startup: await buildSessionStartupContextPrelude({ workspaceDir, cfg }) };
    }
    await fs.writeFile(path.join(dir, "native.json"), JSON.stringify(result));
  } finally {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  }
}, 120_000);
