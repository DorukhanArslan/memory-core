// Run from the pinned checkout so tsx resolves the upstream TypeScript modules.
import { AsyncLocalStorage } from "node:async_hooks";
import { mock } from "node:test";
import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [directory, fixtureFile] = process.argv.slice(2);
const fixture = JSON.parse(await fs.readFile(fixtureFile, "utf8"));
const root = path.join(directory, "memory-workspace");
const load = name => import(pathToFileURL(path.resolve(name)));
const extension = name => load("extensions/memory-core/src/" + name + ".ts");
const { listMemoryFiles } = await load("packages/memory-host-sdk/src/host/internal.ts");
const { readMemoryFile } = await load("packages/memory-host-sdk/src/host/read-file.ts");
const { getMemorySearchManager } = await extension("memory/index");
const { buildMemorySearchPresentation } = await extension("tools.citations");
const { scrubMemoryContent } = await extension("memory-forget-content");
const { writeStore } = await extension("short-term-promotion-store");
const { repairShortTermPromotionArtifacts } = await extension("short-term-promotion-artifacts");
const { rankShortTermPromotionCandidates, applyShortTermPromotions } = await extension("short-term-promotion");
const { configureMemoryCoreDreamingState } = await extension("dreaming-state");
const { createPluginStateKeyedStoreForTests } = await load("src/plugin-sdk/plugin-state-test-runtime.ts");
configureMemoryCoreDreamingState(options => createPluginStateKeyedStoreForTests("memory-core", options));
const rows = {};
rows.fileDiscovery = (await listMemoryFiles(root)).map(file => path.relative(root, file)).sort();
const excerpt = await readMemoryFile({ workspaceDir: root, ...fixture.excerpt });
rows.excerpt = { path: excerpt.path, text: excerpt.text };
const cfg = {
  plugins: { enabled: false },
  memory: { backend: "builtin", search: { provider: "none", rememberAcrossConversations: false,
    sync: { watch: false }, cache: { enabled: false }, store: { vector: { enabled: false } } } },
  agents: { defaults: { workspace: root }, entries: { main: {workspace: root} } },
};
const result = await getMemorySearchManager({ cfg, agentId: "main", runInBackgroundContext: AsyncLocalStorage.snapshot() });
if (!result.manager) throw Error(result.error ?? "No search manager");
try {
  await result.manager.sync({force: true, reason: "manual"});
  mock.timers.enable({apis: ["Date"], now: fixture.nowMs});
  const hits = await result.manager.search(fixture.query, {minScore: 0, maxResults: 3});
  const present = [...buildMemorySearchPresentation(hits, true).values()];
  rows.keywordSearch = hits.map(({path, startLine, endLine, snippet, score}) => ({path, startLine, endLine, snippet, score}));
  rows.citations = present.map(({citation, snippet}) => ({citation, snippet}));
} finally {
  mock.timers.reset();
  await result.manager.close();
}
rows.forgetContent = scrubMemoryContent({content: fixture.scrub.content, entryKeys: new Set(), sessionIds: new Set(),
  corpusSnippets: new Set(fixture.scrub.snippets), agentId: "main"});
await writeStore(root, fixture.recall);
const repair = () => repairShortTermPromotionArtifacts({workspaceDir: root});
rows.repair = [await repair(), await repair()];
const options = {workspaceDir: root, nowMs: fixture.nowMs, minScore: 0, minRecallCount: 0, minUniqueQueries: 0, limit: 3, timeZone: "UTC"};
const candidates = await rankShortTermPromotionCandidates(options);
rows.promotionRanking = candidates.map(({key, path, startLine, endLine, score}) => ({key, path, startLine, endLine, score}));
const apply = await applyShortTermPromotions({...options, candidates});
rows.promotionWrite = {appended: apply.appended, reconciledExisting: apply.reconciledExisting,
  applied: apply.appliedCandidates.map(row => row.key), content: await fs.readFile(path.join(root, "MEMORY.md"), "utf8")};
const { forgetMemoryEntries } = await extension("memory-forget");
const { setRuntimeConfigSnapshot } = await load("src/config/config.ts");
setRuntimeConfigSnapshot(cfg);
const note = path.join(root, fixture.forget.path);
await fs.writeFile(note, fixture.forget.content);
rows.forgetWorkspace = [];
for (const dryRun of [true, false]) {
  const report = await forgetMemoryEntries({cfg, agentId: "main", sessionIds: [fixture.forget.sessionId], dryRun});
  rows.forgetWorkspace.push({report, content: await fs.readFile(note, "utf8")});
}
await fs.writeFile(path.join(directory, "memory-results.json"), JSON.stringify(rows));
