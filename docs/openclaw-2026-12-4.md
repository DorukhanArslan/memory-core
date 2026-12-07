# OpenClaw compatibility

OpenClaw `v2026.12.4` is the first and only reference. **24 of 29 observations matched** at SDK revision `bc4a13f` and OpenClaw revision `ba32dcf`. Four accepted differences protect a registered secret in SDK tool output. One open difference affects when session text becomes searchable. The report contains the input hashes and both outputs for each observation. [Reference](../equivalence/reference.json) · [Report](../equivalence/targets/current/evidence.json)

| Behavior | Cases | Observed result |
| --- | ---: | --- |
| Read session history | 2 | Overlapping readers saw the same selected history after reopen. |
| Resume a session | 4 | A system restart retained the settled child reply. An ordinary follow-up omitted it. |
| Restore and append a compaction checkpoint | 2 | The messages and checkpoint fields matched. |
| Replay tool calls during compaction | 4 | Both kept completed calls, removed a pending refused call, and rejected a pending allowed call on OpenAI Responses. Neither ran a tool. |
| Discover files and read an excerpt | 2 | Both found four Markdown files and read the requested line from `MEMORY.md`. |
| Search and cite results | 2 | Both returned the same two hits, in the same order, with equal scores, excerpts, and line citations. |
| Forget content | 2 | Both preserved unrelated text. A preview left the indexed note intact. A commit removed the selected section, one index chunk, and one full-text row. |
| Repair the recall store | 1 | Both removed one dangling entry. The second repair made no change. |
| Rank and promote a candidate | 2 | Both assigned the same score and wrote the same entry to `MEMORY.md`. |
| Mask tool output across providers | 4 | The SDK masked the registered value on all four routes. OpenClaw preserved the original text. |
| Publish session text in the background | 1 | After a burst of updates, the SDK published at 5 seconds. OpenClaw published at 33 seconds. |
| Read the index after publication, while closed, and after restart | 3 | Both returned the same session paths. Both picked up a message written while the indexer was closed. |

The tool returned the same synthetic secret on OpenAI Responses, OpenRouter Chat Completions, Anthropic Messages, and Google Gemini. Each test captured the request after tool execution. A fresh process reopened the session without registering the secret. It read the stored tool message and captured the next provider request. The SDK kept the surrounding text and masked the value at all three points. The provider callbacks ran locally.

The session index test wrote one message at 0 seconds and two more at 3 seconds across two sessions. A separate SQLite reader queried the published full-text index. The SDK timer ran 5 seconds after the first notification. OpenClaw waited 30 seconds after the last notification. The test advanced the scheduling clocks and waited for each background write to finish.

The search tests use keyword search. Vector retrieval still needs direct comparison.

## Reproduce the comparison

Run **Current OpenClaw memory comparison** in GitHub Actions. It installs the pinned checkout, npm archive, and Node 24.22.1. For a local run, use the setup and command in the [workflow](../.github/workflows/equivalence-december.yml).

With `--smoke`, exit 0 permits exact matches and the four documented masking differences. Each expected difference requires the exact SDK mask and the original OpenClaw text at all three points. Exit 1 records an unexpected difference or an SDK masking failure. Exit 2 records a setup or measurement error. The full check also returns 1 while coverage is incomplete.

## Live SDK check

On December 7, 2026, a live test used `openai/gpt-4.1-mini` through OpenRouter. A second process found the saved codename and its source lines. [Tested revision](https://github.com/DorukhanArslan/memory-core/blob/d4512ac7c9ba5d2adee0f6af32d4ac495f8f0ac3/tests/integration/test_langgraph_agent_live.py)
