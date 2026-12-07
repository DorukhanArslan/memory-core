# OpenClaw v2026.12.4 memory comparison

The reference is OpenClaw `v2026.12.4` at commit `ba32dcf00fb71074f3e8bac94d14c1cb009430a0`. The comparison uses Node 24.22.1, the published npm package, the TypeScript source at the tag, and the Python SDK. [Reference and npm integrity hash](../equivalence/reference.json) · [Shared session inputs](../equivalence/targets/current/sessions.json)

## December 7, 2026 results

**All twelve observations matched** at SDK commit `9b7d34f2c2c34994a29fdb7e578228b4fe1ecc29`. The SDK now applies tool permissions before it sends history to the summarizer. [Earlier two differences](https://github.com/DorukhanArslan/memory-core/pull/61) [Raw observations from both implementations](evidence/openclaw-2026-12-4.json)

### Session history and checkpoints

All eight session and checkpoint observations matched. Each implementation wrote the same inputs to its own SQLite store. After the writer exited, a second process reopened the session. [Earlier eight-case report](https://github.com/DorukhanArslan/memory-core/blob/9bd92e8a6d5884e95549c3bc0d2521245ec23f4d/docs/evidence/openclaw-2026-12-4.json)

| Behavior | Result | Observation |
| --- | --- | --- |
| Reopen a branched session | Matched | The side-branch note remained on disk. Only the meeting note on the selected branch entered the context. |
| Read overlapping history | Matched | After one reader closed, the other read the same four entry IDs in the same order. |
| Read history before a new turn | 2/2 matched | Both the restart and ordinary follow-up sessions showed the prior request and the child agent’s result on reopening. |
| Start an ordinary follow-up turn | Matched | Both implementations kept the prior request and removed the child agent’s result from the visible branch. |
| Start a turn with a system restart message | Matched | Both implementations kept the prior request and the child agent’s reply “The helper confirmed Monday.” on the visible branch. |
| Read a saved compaction checkpoint | Matched | Both implementations restored the same context, including the summary, the first retained message, and the next message. |
| Write and read a new compaction checkpoint | Matched | The parent entry, timestamp, retained message, pre-compaction token count, and resulting context matched. Each implementation verified its generated checkpoint ID against the persisted entry. |

The restart and ordinary follow-up cases use identical prompt text, prior messages, and child result. Only the new message’s `internal_system/restart` provenance differs. At SDK commit `fc01f886`, the restart case was the only mismatch. The SDK detached the child result when selecting the visible history for the new turn. With the fix, the original result remains on the branch and appears once in the SDK model request. [Before the fix](https://github.com/DorukhanArslan/memory-core/blob/452b1fd2dba25f68688c9f3479ae8462e458f8cf/docs/evidence/openclaw-2026-12-4.json) · [SDK regression test](../tests/unit/test_model_prompt.py)

### Tool replay during compaction

The four cases use the OpenAI Responses route and the same stored assistant message with two tool calls. The first call, `lookup_day`, is always allowed and has the saved result “Monday.” For the second call, `lookup_room`, the fixture varies permission at compaction time and whether the earlier call has a saved result (“Library”). Both tools remain defined. [Shared inputs](../equivalence/targets/current/tool-replay.json)

| Permission for `lookup_room` | Saved result | OpenClaw v2026.12.4 | SDK | Result |
| --- | --- | --- | --- | --- |
| Allowed | Present | Retains both call/result pairs | Retains both pairs | Matched |
| Refused | Present | Retains both call/result pairs | Retains both pairs | Matched |
| Allowed | Missing | Rejects the transcript with `dangling_tool_call` before compaction | Rejects the transcript before requesting a summary | Matched |
| Refused | Missing | Drops the unanswered call and compacts the completed `lookup_day` pair | Compacts only the completed pair | Matched |

OpenClaw keeps the refused definition in the compaction session and excludes its name from the replay allowlist. The SDK offers both definitions on the foreground request. A host registration with `execution_allowed=False` keeps its definition and denies dispatch. The SDK summary request carries only `messages`, `previous_summary`, and `split_turn`. Neither implementation invoked a tool in any case. [OpenClaw allowlist](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/embedded-agent-runner/prepared-compaction-runtime.ts#L392) · [OpenClaw transcript repair](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/session-transcript-repair.ts#L163) · [SDK summary request](../memory_core/host/provider_overflow.py)

The OpenClaw probe runs the pinned direct compaction path with production replay cleanup and validation. It captures the session messages handed to the compactor or its rejection reason. The SDK probe triggers context overflow with a scripted provider, captures the summary request, and verifies the retry and persisted checkpoint. The comparison scores ordered tool calls and results, compaction outcomes, and tool invocations. Other provider routes and model-generated summaries remain open. [OpenClaw probe](../equivalence/targets/current/compaction-tools.probe.ts) · [SDK probe](../equivalence/targets/current/compaction_tools.py)

## Reproduce the comparison

In GitHub Actions, select **Current OpenClaw memory comparison** and choose **Run workflow**. The workflow checks out the source tag and installs dependencies from the tag’s pnpm lock and the npm lock recorded for the published package. The same steps work locally. [Setup and command](../.github/workflows/equivalence-december.yml)

`scripts/check_equivalence.py` selects this tag by default. With `--smoke`, it evaluates the twelve observations above and returns 0 when all match or 1 when any differ. The default full comparison returns 1 while coverage is incomplete. A setup or measurement error returns 2. The OpenClaw tool probe creates a temporary Vitest file beside the upstream compaction tests and requires a writable checkout. The JSON report includes both outputs, both fixture hashes, the SDK commit, and the measured source trees. To repeat the September or December 3 comparison, select its tag explicitly.

Four upstream tests also passed in the earlier session comparison. They cover overlapping history readers, two restart histories, and the refused tool's definition and replay permissions. To repeat them, install the dependencies in the pinned source checkout and run this command there.

```sh
CI=true pnpm exec vitest run --maxWorkers=1 \
  -t 'keeps a shared-host search open while its sibling endpoint retires|keeps refused compaction definitions without granting replay access|keeps accepted input in context through restart' \
  src/config/sessions/session-transcript-search.worker.test.ts \
  src/agents/embedded-agent-runner/compact.hooks.test.ts \
  src/agents/embedded-agent-runner/run/attempt-session-boundary.orphan.test.ts
```
