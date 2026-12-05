// Local OpenAI-compatible HTTP provider for the published November session-memory hook.
import { createServer } from 'node:http';

export async function startSlugProvider(replyText) {
  const observed = [];
  const server = createServer(async (request, response) => {
    if (request.method !== 'POST' || request.url !== '/v1/chat/completions') {
      response.writeHead(404).end();
      return;
    }
    let body = '';
    for await (const piece of request) body += piece;
    const parsed = JSON.parse(body);
    observed.push({ method: request.method, path: request.url, body: parsed });
    const base = { id: 'chatcmpl-offline-reset', created: 1794960000, model: parsed.model };
    if (!parsed.stream) {
      response.writeHead(200, { 'Content-Type': 'application/json' });
      response.end(JSON.stringify({ ...base, object: 'chat.completion',
        choices: [{ index: 0, message: { role: 'assistant', content: replyText }, finish_reason: 'stop' }] }));
      return;
    }
    response.writeHead(200, { 'Content-Type': 'text/event-stream' });
    for (const [delta, reason] of [[{ role: 'assistant', content: replyText }, null], [{}, 'stop']]) {
      const chunk = { ...base, object: 'chat.completion.chunk', choices: [{ index: 0, delta, finish_reason: reason }] };
      response.write('data: ' + JSON.stringify(chunk) + '\n\n');
    }
    response.end('data: [DONE]\n\n');
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return { baseUrl: 'http://127.0.0.1:' + server.address().port + '/v1', observed,
    close: () => new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve())) };
}
