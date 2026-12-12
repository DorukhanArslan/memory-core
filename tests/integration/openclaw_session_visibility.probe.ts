import fs from "node:fs/promises";
import path from "node:path";
import * as sessions from "openclaw/plugin-sdk/memory-core-host-engine-sessions";
import { upsertSessionEntry } from "openclaw/plugin-sdk/session-store-runtime";
import { it, vi } from "vitest";
import { filterMemorySearchHitsBySessionVisibility } from "./session-search-visibility.js";

it("filters transcript hits using persisted session owners and the supplied archive inventory", async () => {
  const root = process.env.VISIBILITY_CASE_DIR!;
  const f = JSON.parse(await fs.readFile(path.join(root, "cases.json"), "utf8"));
  const store = path.join(root, "state/agents/main/sessions/sessions.json");
  const save = async ([key, entry]) => await upsertSessionEntry({storePath: store, agentId: "main", sessionKey: key, entry});
  for (const row of Object.entries(f.entries)) await save(row);
  vi.spyOn(sessions, "loadArchivedSessionsAsync").mockImplementation(async ({archiveNames}) =>
    f.archives.filter(row => archiveNames.includes(row.archiveName)));
  vi.spyOn(sessions, "readSessionResetRecallCutoff").mockResolvedValue({ state: "absent" });
  const observed = {};
  for (const c of f.cases) {
    if (c.alias) await save(c.alias);
    const hits = await filterMemorySearchHitsBySessionVisibility({cfg: {session: {store},
      agents: {entries: {main: {}}}, tools: {sessions: {visibility: c.visibility}}},
      requesterSessionKey: c.requester, conversationRecall: c.recall,
      sandboxed: false, agentId: "main", hits: f.hits});
    observed[c.name] = hits.map(hit => hit.path);
  }
  await fs.writeFile(path.join(root, "observed.json"), JSON.stringify(observed));
}, 120_000);
