# Memory console

Run the console from the repository root and open it in your browser. [Local console](http://127.0.0.1:3000)

```bash
python -m pip install ".[demo]"
python -m uvicorn demo.app:app --host 127.0.0.1 --port 3000
```

## A first conversation

Send `/remember Our project review is on Thursday.` and open **View changes** under the reply to see the lines added to `MEMORY.md`. Then send `/search project review` and click the citation to read those lines beside the conversation. The file explorer also opens Markdown files in nested folders.

Local commands run directly against the SDK. Use `/journal` to append to the daily journal, or `/prefer` to save a preference. In local mode, a plain message searches memory. **Tools** lets you choose an SDK operation and supply its arguments in the same conversation.

## Working with the SDK

| View | What you can try |
| --- | --- |
| Files and sources | Browse Markdown, create documents from the tool library, edit files, or follow a citation to highlighted lines. The editor detects concurrent changes. |
| Search and writing | Search memory or session history, save and correct notes, forget entries, and set preferences. Semantic search uses the configured embedding provider. |
| Sessions | Compare the context used for main, subagent, and scheduled sessions. Record turns, reopen conversations, archive a session, or flush to a journal. Inspect LangGraph transcript rows and redacted text. |
| Maintenance | Refresh the index, collect journal signals, run light, REM, or deep consolidation, promote entries, and audit or repair maintenance records. Schedule jobs and run a heartbeat. |
| Subject memory | Write and retrieve notes for a subject, inspect its model context, stream a model response, or summarize a conversation. |
| Inspector | **Context** shows the live workspace and files attached to the prompt. **Inspect turn** opens inputs, outputs, changes, and the system prompt captured for a model turn. **Source** shows the current file. |

## Model access

From the repository checkout, pass your application’s key directly to the panel when you create it. This example prompts once in the terminal. An application that already holds the key can pass that value directly.

```python
from getpass import getpass

import uvicorn

from demo.app import create_app

app = create_app(api_key=getpass("OpenAI API key: "))
uvicorn.run(app, host="127.0.0.1", port=3000)
```

Open the panel and send a plain message such as “Remember that our project review is on Thursday.” The server calls the model and runs its requested memory tools through the SDK. The browser receives the reply, tool activity, and connection status. The supplied key stays on the server.

The panel uses a tab key from **Connect GPT** first, then the key passed to `create_app`, then the server’s `OPENAI_API_KEY`. A tab key clears on reload. The dialog shows the configured model and destination host. Override the defaults with `OPENAI_MODEL`, `OPENAI_EMBEDDING_MODEL`, and `OPENAI_BASE_URL`.

**SDK online** indicates the local workspace is available. **GPT offline** means the console has no key. **Key configured** means a credential is available. **Check access** looks up the configured model with the provider and can report **Model accessible**. A successful chat turn displays **Chat verified**. A compatible provider may support chat without supporting the model lookup.

Opening the workspace and running keyword searches stay local. Model chat, live subject turns, summaries, and hybrid searches send their inputs to the provider when invoked. Hybrid search can send the selected workspace’s indexable memory documents to the embedding provider.

## Storage

Personal and work notebooks live under `~/.memory-core/notebook/{personal,work}/`. Set `MEMORY_CORE_NOTEBOOK_DIR` to choose their parent directory. Existing notebooks and archived conversations open in place. Each workspace keeps its messages and turn evidence in a local SQLite database. Saved diffs show what changed at the time of a turn. The explorer follows regular Markdown files, skips Git metadata and symlinks, and supports editing files up to 4 MiB. [SDK operations](../demo/console.py)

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
