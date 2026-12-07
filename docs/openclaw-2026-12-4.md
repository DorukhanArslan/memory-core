# OpenClaw compatibility

The SDK has one reference and no runtime version selector. The first supported reference is OpenClaw `v2026.12.4`, source commit `ba32dcf00fb71074f3e8bac94d14c1cb009430a0`. **All 12 registered session and compaction observations matched** at SDK commit `9b7d34f2c2c34994a29fdb7e578228b4fe1ecc29`. Other memory functions need separate measurements. [Reference](../equivalence/reference.json) · [Inputs and both outputs](../equivalence/targets/current/evidence.json)

| Behavior | Cases | Result |
| --- | ---: | --- |
| Reopen the selected branch and read it with overlapping readers | 2 | Both stores returned the same selected history. |
| Reopen and admit a restart or ordinary follow-up | 4 | Only the system restart retained the child agent’s result on admission. |
| Reopen and append a compaction checkpoint | 2 | Both stores restored the same retained messages and checkpoint fields. |
| Replay completed calls to allowed or refused tools | 2 | Both preserved the original calls and results. |
| Replay an unanswered call to a refused tool | 1 | Both removed the call and compacted the completed pair. |
| Replay an unanswered call to an allowed tool | 1 | Both rejected the OpenAI Responses transcript before summarization. |

The tool comparison used a scripted provider. Neither implementation executed a tool. [Original measurements](https://github.com/DorukhanArslan/memory-core/pull/61)

## Reproduce the result

Run **Current OpenClaw memory comparison** in GitHub Actions. The workflow installs the pinned source, the published npm archive, and Node 24.22.1. It uploads the outputs from both implementations. For a local run, use the [same setup and command](../.github/workflows/equivalence-december.yml).

With `--smoke`, exit 0 means all registered cases matched. Exit 1 records a difference. Exit 2 records a setup or measurement error. The full check also returns 1 while coverage is incomplete.

## Other checks

A live SDK test used `openai/gpt-4.1-mini` through OpenRouter on December 7, 2026. A second process found the saved codename and its source lines. [Tested revision](https://github.com/DorukhanArslan/memory-core/blob/d4512ac7c9ba5d2adee0f6af32d4ac495f8f0ac3/tests/integration/test_langgraph_agent_live.py)

The SDK masks sensitive tool output. Record any difference observed in the current upstream release as an intentional difference. Full parity across the memory subsystem remains open.
