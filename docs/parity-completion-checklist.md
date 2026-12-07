# OpenClaw memory compatibility

**OpenClaw v2026.12.4** is the sole active parity target. To select this profile, use `MemoryConfig(openclaw_version="v2026.12.4", ...)`. The SDK defaults to v2026.9.9. Earlier results below identify the SDK or OpenClaw release they cover. [v2026.12.4 comparison](openclaw-2026-12-4.md)

## Results for the active target

**Ten of twelve observations matched.** All eight session history, restart, and checkpoint observations matched. Both implementations also retained completed tool calls and their results during compaction, including calls to a tool subsequently refused. Two OpenAI Responses cases remain open. OpenClaw drops an unanswered call to a refused tool and rejects a transcript with an unanswered call to an allowed tool. The SDK passes the unanswered call to its summarizer in both cases. [Results and reproduction steps](openclaw-2026-12-4.md)

## Earlier SDK and v2026.12.3 checks

| Behavior | Status | Evidence |
| --- | --- | --- |
| Save a preference, close the application, and retrieve it | Verified in the SDK | From a clean Python installation, a second process searched SQLite and found the preference on the cited lines of the returned file. |
| Change a preference | Verified in the SDK | The example replaced espresso with matcha. A search for the old preference returned no result, and the new preference could be read from its source. |
| Forget a preference | Verified in the SDK | A fresh process confirmed the deleted preference was absent from both the file and search results. A separately saved hobby remained readable. This check covers one durable note entry. |
| Isolate two users’ notes | Verified in the SDK | Each user had a separate workspace and could retrieve their own notes. Searches for the other user’s distinctive terms returned no results. |
| Search by path, read line ranges, and publish an index | Compared with OpenClaw for the recorded cases | All 70 line-range reads returned the same response. The comparison also covered exact-path search and interrupted index publication. |
| Use a memory tool from a fresh GPT conversation | Verified in a live test | The first agent wrote a project codename to a daily note. A second agent started with empty chat history, found the same note with a memory tool, and returned the correct codename. |
| Expose secrets to the model and transcript | Intentional difference | OpenClaw v2026.12.3 passed a synthetic secret from a tool response to the model and the transcript. The SDK masked it. |
| Close two conversations concurrently | Partially compared | Both notes and their sources were preserved. Full recovery after a failure remains open. |
| Maintain shared profiles and repair conversations | Known difference | OpenClaw’s repair can affect multiple users. The messages sent to the model can also differ for damaged conversations. |
| Open a new workspace, handle oversized model input, and open an index | Known difference | Differences include startup templates, the number of requests for a very long conversation, and handling an index with a missing model name. |

On December 7, 2026, the live test ran against `openai/gpt-4.1-mini` through OpenRouter and reported `1 passed in 7.62s`. It verified that the tool response contained both the source path `memory/2026-12-07.md` and the run-specific codename `orchid-560215`. [Tested commit `d4512ac` and test source](https://github.com/DorukhanArslan/memory-core/blob/d4512ac7c9ba5d2adee0f6af32d4ac495f8f0ac3/tests/integration/test_langgraph_agent_live.py#L37)

The SDK checks use local keyword search. One runnable example covers source citations, process restart, and user isolation. The December report tracks each condition left open by the historical comparison. [Portable example](../examples/portable_memory.py) · [Live GPT check](../tests/integration/test_langgraph_agent_live.py) · [December comparison and open conditions](openclaw-2026-12-3-equivalence.md)

## Updating the checklist for a new OpenClaw release

1. Review the release notes and memory-related code changes since the last tag examined. Record the new tag and source commit.
2. Keep entries and their latest evidence for behaviors that still apply. Update the example when a behavior changes, add a row for a new feature, and record the last supported release for a removed feature. Mark any behavior that still needs measurement on the new release.
3. Run both implementations with the same inputs for each affected behavior. For a note-naming change, compare the files produced when two conversations close concurrently. For shared storage or index changes, also check saving, reopening, and user isolation. Record the result and target version in the row.

**Historical coverage.** The fixed September checklist reached 125/128 against v2026.9.9 and 59/128 against v2026.12.3. Each count applies to its measured release. Full parity for the active target remains open. [Earlier tracker](https://github.com/DorukhanArslan/memory-core/blob/55c3951f407bb941ff16ef8fd25e3a6f4503e6f5/docs/parity-completion-checklist.md) · [Fixed comparison details](full-equivalence-checklist.md)
