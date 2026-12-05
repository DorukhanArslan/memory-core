# Bellek defteri

Tarayıcıdaki bu küçük uygulama, kurulu Python SDK’sının kaydetme, arama, kaynak okuma, düzeltme ve unutma işlemlerini gösterir. Yerel kelime araması kullanır. API anahtarı gerektirmez.

Depo kökünden başlat:

```bash
python -m pip install ".[demo]"
python -m uvicorn demo.app:app --host 127.0.0.1 --port 3000
```

[Defteri aç](http://127.0.0.1:3000). **Bu notu dene** düğmesi örneği yazı alanına taşır. **Kaydet**’e basıp `kahve` ara. Dosya adını açınca aramanın bulduğu satırları görürsün. Aramayı temizleyerek kaydı **Düzenle** veya **Unut** işlemiyle değiştirebilirsin. İş defterine geçerek iki çalışma alanını ayrı ayrı deneyebilirsin.

| Ekrandaki işlem | Uygulamanın çağırdığı SDK API’si |
| --- | --- |
| Defteri aç | `Memory.from_workspace(...)` |
| Notu kaydet | `memory.curator().add_memory_entry(...)` |
| Kelime ara ve kaynağını oku | `memory.search(...)`, `memory.get(...)` |
| Notu düzenle veya unut | `replace_memory_entry(...)`, `remove_memory_entry(...)` |

Her defterin kendi Markdown dosyası ve SQLite dizini vardır. Uygulama varsayılan olarak `~/.memory-core/notebook/` altında çalışır. Yeri `MEMORY_CORE_NOTEBOOK_DIR` ile seçebilirsin. Pencereyi kapatmak veya sunucuyu yeniden başlatmak notları saklar. Kişisel ve iş defteri aynı yerel uygulamanın iki çalışma alanıdır. [Uygulama kodu](../demo/app.py)

Eski Lab’ın tarihsel tanılama ekranları ve kullanım kılavuzu Git geçmişinde saklıdır. [Eski kılavuz](https://github.com/DorukhanArslan/memory-core/blob/0bfd82544f8a4cac36eb1fa3f972438bef9f374b/docs/lab.md)

## Oracle checkout

Historical integration tests run the real OpenClaw TypeScript through
`scripts/openclaw_oracle_runner.ts`, which supports only the parity pin, release tag
`v2026.9.6` (`eb377ac59e6`, `memory_core/parity/upstream.py`). The default checkout is
`/tmp/openclaw-head`; `OPENCLAW_ORACLE_REPO` points elsewhere. The oracle expects this exact revision.

The tag's `package.json` asks for Node `>=24.16.0 <25 || >=26.1.0` (its SQLite state refuses
Node 25). The runner starts through the checkout's `tsx`, which runs the first `node` on
`PATH`; `OPENCLAW_ORACLE_NODE` names a node binary to use instead (its directory goes first on
`PATH` for the runner, `pnpm` and the run-loop Vitest). tsx, pnpm and Vitest start through
`#!/usr/bin/env node`, so the configured value is resolved to an absolute path (a bare name is
looked up on `PATH`) and must be a binary or symlink named `node`: an alias such as `node24`
is refused with `oracle-node-unsupported`, since the next `node` on `PATH` would run instead of
it. Before each run the oracle client checks the resolved Node against `engines.node` and fails
fast with `oracle-node-unsupported` (or `oracle-node-missing` for a binary that does not run)
instead of failing inside TS.

With `<node-dir>` a directory whose `node` is in that range (for example a version manager's
Node 24 install):

```bash
git clone https://github.com/openclaw/openclaw /tmp/openclaw-head
git -C /tmp/openclaw-head checkout v2026.9.6
(cd /tmp/openclaw-head && PATH=<node-dir>:$PATH \
  npx --yes pnpm@12.4.0 install --ignore-scripts --frozen-lockfile)
export OPENCLAW_ORACLE_REPO=/tmp/openclaw-head
export OPENCLAW_ORACLE_NODE=<node-dir>/node
```

Use a short, fresh `TMPDIR` per run (long paths break tsx's IPC sockets); the runner gives
every operation its own `OPENCLAW_STATE_DIR` and never touches `~/.openclaw`.

One accepted exception to leaving the checkout untouched: the run-loop oracle
(`demo/openclaw_run_loop_oracle.py`) writes
`src/agents/embedded-agent-runner/memory-core-overflow-run-loop.oracle.test.ts` for the length of
one Vitest run and removes it in a `finally` block, because the checkout's Vitest projects only
collect test files inside the repo and the case imports the run-loop harness by relative path.
A killed run can leave the file behind; the next run removes that stale copy and reports it (a
`RuntimeWarning` and `staleTestFileRemoved` in the result), and `git -C <checkout> status`
shows it in between. Run one run-loop oracle per checkout at a time.
