# OpenClaw v2026.12.4 memory comparison

The reference is OpenClaw `v2026.12.4` at commit `ba32dcf00fb71074f3e8bac94d14c1cb009430a0`. The comparison uses Node 24.22.1, the published npm package, the TypeScript source at the tag, and the Python SDK. [Reference and npm integrity hash](../equivalence/reference.json) · [Shared session inputs](../equivalence/targets/current/sessions.json)

## December 7, 2026 results

**Seven of eight observations matched** at SDK commit `fc01f8868d4ec6d493cde1241c8989f30c36444f`. Each implementation wrote the same inputs to its own SQLite store. After the writer exited, a second process reopened the session. [Raw observations from both implementations](evidence/openclaw-2026-12-4.json)

| Behavior | Result | Observation |
| --- | --- | --- |
| Reopen a branched session | Matched | The side-branch note remained on disk. Only the meeting note on the selected branch entered the context. |
| Read overlapping history | Matched | After one reader closed, the other read the same four entry IDs in the same order. |
| Read history before a new turn | 2/2 matched | Both the restart and ordinary follow-up sessions showed the prior request and the child agent’s result on reopening. |
| Start an ordinary follow-up turn | Matched | Both implementations kept the prior request and removed the child agent’s result from the visible branch. |
| Start a turn with a system restart message | **Mismatched** | OpenClaw kept both the prior request and the reply “The helper confirmed Monday.” Of those two messages, only the request remained on the SDK’s visible branch. |
| Read a saved compaction checkpoint | Matched | Both implementations restored the same context, including the summary, the first retained message, and the next message. |
| Write and read a new compaction checkpoint | Matched | The parent entry, timestamp, retained message, pre-compaction token count, and resulting context matched. Each implementation verified its generated checkpoint ID against the persisted entry. |

The restart and ordinary follow-up cases use identical prompt text, prior messages, and child result. Only the new message’s `internal_system/restart` provenance differs. The mismatch appears when the new turn selects its visible history.

Four tests in the pinned OpenClaw source also passed. They cover a shared history search after a sibling reader closes, restart handling for two prior-message histories, and a refused tool whose definition remains available during compaction while replay access stays blocked. A paired SDK check for that tool behavior remains open. The checkpoint comparisons use supplied summaries. Model-generated summaries and full memory parity remain open. [History search](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/config/sessions/session-transcript-search.worker.test.ts) · [Restart](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/embedded-agent-runner/run/attempt-session-boundary.orphan.test.ts) · [Compaction](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/embedded-agent-runner/compact.hooks.test.ts)

## Reproduce the comparison

In GitHub Actions, select **Current OpenClaw memory comparison** and choose **Run workflow**. The workflow checks out the source tag and installs dependencies from the tag’s pnpm lock and the npm lock recorded for the published package. The same steps work locally. [Setup and command](../.github/workflows/equivalence-december.yml)

`scripts/check_equivalence.py` selects this tag by default. With `--smoke`, it evaluates the eight observations above and returns 0 when all match or 1 when any differ. The default full comparison returns 1 while coverage is incomplete. A setup or measurement error returns 2. The JSON report includes both implementations’ outputs, the SDK commit, and the measured source tree. To repeat the September or December 3 comparison, select its tag explicitly.

To run the four upstream tests, install the dependencies in the pinned source checkout and run the following command from that checkout.

```sh
CI=true pnpm exec vitest run --maxWorkers=1 \
  -t 'keeps a shared-host search open while its sibling endpoint retires|keeps refused compaction definitions without granting replay access|keeps accepted input in context through restart' \
  src/config/sessions/session-transcript-search.worker.test.ts \
  src/agents/embedded-agent-runner/compact.hooks.test.ts \
  src/agents/embedded-agent-runner/run/attempt-session-boundary.orphan.test.ts
```
