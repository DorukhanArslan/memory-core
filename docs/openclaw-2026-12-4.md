# OpenClaw compatibility

OpenClaw `v2026.12.4` is the first and only reference. The SDK uses one runtime. **All 21 registered observations matched** at SDK revision `ad93699` and OpenClaw revision `ba32dcf`. The report contains the input hashes and both outputs for each observation. [Reference](../equivalence/reference.json) · [Report](../equivalence/targets/current/evidence.json)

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

The search test uses SQLite keyword search and a fixed clock. The report covers the examples in the table. Vector retrieval, background session ingestion, and redaction across providers still need direct comparison. The SDK masks sensitive tool output.

## Reproduce the comparison

Run **Current OpenClaw memory comparison** in GitHub Actions. It installs the pinned checkout, npm archive, and Node 24.22.1. For a local run, use the setup and command in the [workflow](../.github/workflows/equivalence-december.yml).

With `--smoke`, exit 0 means all registered cases matched. Exit 1 records a difference. Exit 2 records a setup or measurement error. The full check also returns 1 while coverage is incomplete.

## Live SDK check

On December 7, 2026, a live test used `openai/gpt-4.1-mini` through OpenRouter. A second process found the saved codename and its source lines. [Tested revision](https://github.com/DorukhanArslan/memory-core/blob/d4512ac7c9ba5d2adee0f6af32d4ac495f8f0ac3/tests/integration/test_langgraph_agent_live.py)
