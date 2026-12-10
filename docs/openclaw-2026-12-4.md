# OpenClaw compatibility

OpenClaw `v2026.12.4` is the first and only reference for SDK 0.2.0. **50 of 54 observations matched** at SDK revision `8cb0b70` and OpenClaw revision `ba32dcf`. Four accepted differences protect a registered secret in SDK tool output. The report contains the input hashes and both outputs for each observation. [Reference](../equivalence/reference.json) · [Report](../equivalence/targets/current/evidence.json)

| Behavior | Cases | Observed result |
| --- | ---: | --- |
| Read session history | 2 | Overlapping readers saw the same selected history after reopen. |
| Resume a session | 4 | A system restart retained the settled child reply. An ordinary follow-up omitted it. |
| Restore and append a compaction checkpoint | 2 | The messages and checkpoint fields matched. |
| Replay tool calls during compaction | 4 | Both kept completed calls, removed a pending refused call, and rejected a pending allowed call on OpenAI Responses. Neither ran a tool. |
| Discover files and read an excerpt | 2 | Both found four Markdown files and read the requested line from `MEMORY.md`. |
| Search by keyword and cite results | 2 | Both returned the same two hits, in the same order, with equal scores, excerpts, and line citations. |
| Search by vector or hybrid score | 16 | Both returned the same ordered hits, scores, excerpts and line citations before and after reopen. |
| Forget content | 2 | Both preserved unrelated text. A preview left the indexed note intact. A commit removed the selected section, one index chunk, and one full-text row. |
| Forget a note during a full index refresh | 5 | Both found the note before deletion. Only the control note appeared after deletion, after the stale refresh stopped, in a new process, and after a fresh rebuild. |
| Repair the recall store | 1 | Both removed one dangling entry. The second repair made no change. |
| Rank and promote a candidate | 2 | Both assigned the same score and wrote the same entry to `MEMORY.md`. |
| Mask tool output across providers | 4 | The SDK masked the registered value on all four routes. OpenClaw preserved the original text. |
| Publish a burst of session writes | 2 | Both returned all three messages 30 seconds after the last write. |
| Close and reopen the index | 3 | The previous results stayed available. Both added the offline message after the next quiet period. |
| Index during agent activity | 3 | Both waited for the turn to finish. The five-minute check picked up continuous writes and a missed notification. |

The tool returned the same synthetic secret on OpenAI Responses, OpenRouter Chat Completions, Anthropic Messages, and Google Gemini. Each test captured the request after tool execution. A fresh process reopened the session without registering the secret. It read the stored tool message and captured the next provider request. The SDK kept the surrounding text and masked the value at all three points. The provider callbacks ran locally.

The index tests read committed results from a separate SQLite connection. Writes at 0 and 3 seconds first appeared at 33 seconds. A 40-second turn postponed ordinary indexing until 30 seconds after the turn ended. During five minutes of writes at 20-second intervals, both indexes published at the recovery check. A later check found an unannounced write while the agent was still busy. [OpenClaw scheduling rules](https://github.com/openclaw/openclaw/blob/v2026.12.4/docs/concepts/memory-builtin.md#L188-L203)

The refresh test pauses indexing after it reads a session-tagged note. The forget operation removes that note while the refresh is paused. Both systems reject the stale refresh when it resumes. A new process searches the same persisted SQLite index with the same session key before it requests a rebuild. [Test inputs](../equivalence/targets/current/forget-refresh.json) · [Reference run](https://github.com/DorukhanArslan/memory-core/actions/runs/48533687555)

The retrieval tests use six notes, fixed embeddings and a fixed date. Hybrid search put the note containing “puncture repair” first. Vector-only search put the note about patching an inner tube first. At a relevance threshold of 0.65, both systems kept a 30-day-old vector hit and displayed its decayed score of 0.5. Reopening each index reused the stored embeddings.

OpenClaw enables hybrid search by default. The probe marks full-text search unavailable to exercise its vector-only path. The SDK scans the stored vectors and uses sqlite-vec distance precision for indexed search. The tests compare results on SQLite. [Search fixture](../equivalence/targets/current/retrieval.json) · [Reference run](https://github.com/DorukhanArslan/memory-core/actions/runs/48527995739)

## Reproduce the comparison

Run **Current OpenClaw memory comparison** in GitHub Actions. It installs the pinned checkout, npm archive, and Node 24.22.1. For a local run, use the setup and command in the [workflow](../.github/workflows/equivalence-december.yml).

With `--smoke`, exit 0 permits exact matches and the four documented masking differences. Each expected difference requires the exact SDK mask and the original OpenClaw text at all three points. Exit 1 records an unexpected difference or an SDK masking failure. Exit 2 records a setup or measurement error. The full check also returns 1 while coverage is incomplete.

## Live SDK check

On December 7, 2026, a live test used `openai/gpt-4.1-mini` through OpenRouter. A second process found the saved codename and its source lines. [Tested revision](https://github.com/DorukhanArslan/memory-core/blob/d4512ac7c9ba5d2adee0f6af32d4ac495f8f0ac3/tests/integration/test_langgraph_agent_live.py)
