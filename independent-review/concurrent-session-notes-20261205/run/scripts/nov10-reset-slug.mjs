// Run with an empty process environment (apart from PATH) and the sealed 2026.11.10 package.
import * as fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { spawn } from 'node:child_process';
import { startSlugProvider } from './nov10-reset-slug-provider.mjs';

const [release, scratch, python, sdkRoot, profile = 'success'] = process.argv.slice(2);
if (!release || !scratch || !python || !sdkRoot || !['success', 'error-text'].includes(profile))
  throw new Error('expected package, new scratch directory, Python, SDK checkout, and optional success or error-text profile');
await fs.mkdir(scratch);
const home = path.join(scratch, 'home'), state = path.join(scratch, 'state'), workspace = path.join(scratch, 'workspace');
for (const dir of [home, state, workspace]) await fs.mkdir(dir);
Object.assign(process.env, { HOME: home, OPENCLAW_HOME: home, OPENCLAW_CONFIG_PATH: path.join(home, 'openclaw.json'),
  OPENCLAW_STATE_DIR: state, FS_SAFE_NATIVE_MODE: 'require', TZ: 'UTC' });
const pkg = JSON.parse(await fs.readFile(path.join(release, 'package.json'), 'utf8'));
if (pkg.name !== 'openclaw' || pkg.version !== '2026.11.10') throw new Error('unexpected OpenClaw release');
const owner = file => import(pathToFileURL(path.join(release, 'dist', file)));
const hooks = await owner('internal-hooks-ZsVb-CoV.mjs');
const { default: handler, flushSessionMemoryWritesForTest } = await owner('bundled/session-memory/handler.js');
const reply = profile === 'success' ? 'Recipe / Cards' : 'API request error: insufficient quota';
const expectedName = profile === 'success' ? '2026-11-18-recipe-cards.md' : '2026-11-18-1106.md';
const phrase = 'A quiet kitchen needs a box for recipe cards.';
const provider = await startSlugProvider(reply);
const model = 'reset-slug-probe';
const cfg = {
  plugins: { allow: ['openai'] },
  agents: { entries: { main: { workspace } }, defaults: { model: { primary: 'localreset/' + model }, workspace, userTimezone: 'UTC', timeoutSeconds: 30 } },
  models: { providers: { localreset: { api: 'openai-completions', baseUrl: provider.baseUrl,
    apiKey: 'local-fixture', models: [{ id: model, name: 'Offline reset provider', api: 'openai-completions', reasoning: false, input: ['text'], cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, contextWindow: 64000, maxTokens: 4096 }] } } },
  hooks: { internal: { enabled: true, entries: { 'session-memory': { enabled: true, llmSlug: true } } } },
};
await fs.writeFile(process.env.OPENCLAW_CONFIG_PATH, JSON.stringify(cfg));
const runtime = await owner('plugin-sdk/runtime-config-snapshot.js');
await runtime.captureRuntimeConfigAsyncReader()();
const sessions = await owner('session-accessor-D_ODwBZ_.mjs');
const storePath = path.join(state, 'agents', 'main', 'sessions', 'sessions.json');
const sessionKey = 'agent:main:recipes';
const sessionId = 'recipe-notes';
const scope = { agentId: 'main', sessionId, sessionKey, storePath };
const eventTime = new Date('2026-11-18T11:06:00Z');
const events = [{ type: 'message', id: 'recipe', parentId: null,
  message: { role: 'user', content: phrase, __openclaw: { senderIsOwner: true } } }];
const seeded = await sessions.createSessionEntryWithTranscript(scope, async () => ({ ok: true,
  entry: { sessionId, updatedAt: eventTime.getTime() }, transcriptEvents: events }), { cwd: workspace });
assert.equal(seeded.ok, true);
assert.deepEqual(sessions.loadTranscriptEventsSync(scope), events);
const context = { cfg, agentId: 'main', workspaceDir: workspace, previousSessionEntry: { sessionId },
  storePath, commandSource: 'cli' };
const event = hooks.createInternalHookEvent('command', 'reset', 'agent:main:recipes', context);
event.timestamp = eventTime;
try {
  hooks.registerInternalHook('command:reset', handler);
  await hooks.triggerInternalHook(event);
  await flushSessionMemoryWritesForTest();
  const directory = path.join(workspace, 'memory');
  const notes = [];
  for (const name of (await fs.readdir(directory)).filter(name => name.endsWith('.md')).sort()) {
    notes.push({ name, content: await fs.readFile(path.join(directory, name), 'utf8') });
  }
  const nativeRequests = provider.observed.slice();
  const child = spawn(python, [fileURLToPath(new URL('./nov10-reset-slug-sdk.py', import.meta.url)), scratch, provider.baseUrl],
    { env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1', PYTHONPATH: path.resolve(sdkRoot) },
      stdio: ['pipe', 'pipe', 'inherit'] });
  const chunks = [];
  child.stdout.on('data', chunk => chunks.push(chunk));
  child.stdin.end(JSON.stringify({ events, nowMs: eventTime.getTime(), sessionKey, sessionId, model }));
  const status = await new Promise((resolve, reject) => { child.on('error', reject); child.on('close', resolve); });
  if (status !== 0) throw new Error('SDK probe failed: ' + status);
  const sdk = JSON.parse(Buffer.concat(chunks));
  const sdkRequests = provider.observed.slice(nativeRequests.length);
  const sdkPrompt = sdkRequests[0]?.body.messages[0].content;
  const nativeUserMessages = (nativeRequests[0]?.body.messages ?? [])
    .filter(message => message.role === 'user')
    .map(message => typeof message.content === 'string' ? message.content :
        message.content.filter(block => block.type === 'text').map(block => block.text).join('\n'));
  const evidence = {
    noteNameAndBytesEqual: JSON.stringify(notes) === JSON.stringify(sdk.notes),
    completeSdkSlugPromptInsideNativeUserMessage: typeof sdkPrompt === 'string' && nativeUserMessages.some(text => text.includes(sdkPrompt)),
    wholeProviderRequestEqual: JSON.stringify(nativeRequests) === JSON.stringify(sdkRequests),
  };
  const report = { release: pkg.version, node: process.version, profile, evidence, event: 'command:reset', events, reply, nativeRequests, sdkRequests,
    original: { notes }, sdk };
  await fs.writeFile(path.join(scratch, 'report.json'), JSON.stringify(report, null, 2) + '\n');
  assert.equal(nativeRequests.length, 1, 'no genuine native provider request');
  assert.equal(sdkRequests.length, 1);
  assert.ok(evidence.completeSdkSlugPromptInsideNativeUserMessage);
  assert.ok(sdkPrompt.includes(phrase));
  assert.equal(notes.length, 1);
  assert.equal(notes[0].name, expectedName);
  assert.deepEqual(sdk.notes, notes);
} finally {
  hooks.unregisterInternalHook('command:reset', handler);
  await provider.close();
}
