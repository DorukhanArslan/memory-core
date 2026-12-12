# OpenClaw compatibility for SDK 0.2.0

OpenClaw `v2026.12.4` is the only reference. The scope covers what a Python host, a model, or a second process can observe when using Markdown memory and the SQLite index.

| Evidence | Result |
| --- | --- |
| Same inputs on the SDK and OpenClaw | **50 of 54 observations matched.** Four provider routes had the accepted masking difference. [Recorded outputs](../equivalence/targets/current/evidence.json) |
| Data loss, workspace isolation and masking | **Six additional safeguard scenarios passed on both systems, including a flush retry after writer exit.** One SDK-only check also passed after the writer exited. [Safeguard tests](../tests/integration/test_memory_safeguards.py) |
| Full Python suite with the reference checkout | **3,621 passed, two skipped** on merged SDK `474b9e5` with Python 3.12.14. The two skipped tests use a live provider. [Run the suite](#reproduce-the-results) |
| Reset a session with `/new` or `/reset` | All three startup modes matched the tagged resolver on `474b9e5`, including the entire prompt and startup-context decision. [Source comparison](../tests/integration/test_session_reset_prompt_source.py) · [Merged run](https://github.com/DorukhanArslan/memory-core/actions/runs/48555378277) |
| Full release scope | **Open.** Flush retry and cancellation, default heartbeat migration, and single dispatch per due slot have paired results. See [remaining comparisons](#other-open-comparisons) and [release steps](release.md#publish-020). |

## Recorded comparisons

The report uses [SDK `f0dd3a0`](https://github.com/DorukhanArslan/memory-core/commit/f0dd3a0c9ae25b3344c5fcf7e7002f965c56e68c) and OpenClaw `ba32dcf`. The compaction probe loads the bundled transcript policy for the selected provider. Each case count links to the recorded output. [Pin](../equivalence/reference.json)

| Behavior | Cases | Observed result |
| --- | ---: | --- |
| Read session history | [2](../equivalence/targets/current/evidence.json#L120) | Overlapping readers saw the same selected history after reopen. |
| Resume a session | [4](../equivalence/targets/current/evidence.json#L262) | A system restart retained the settled child reply. An ordinary follow-up omitted it. |
| Restore and append a compaction checkpoint | [2](../equivalence/targets/current/evidence.json#L536) | The messages and checkpoint fields matched. |
| Replay tools during compaction | [4](../equivalence/targets/current/evidence.json#L758) | OpenAI Responses kept completed calls, dropped a pending refused call and supplied an `aborted` result for a pending allowed call. Neither system ran a tool. [Provider replay](../tests/integration/test_compaction_routes_source.py) |
| Discover Markdown and read an excerpt | [2](../equivalence/targets/current/evidence.json#L1098) | Both found four files and read the requested line from `MEMORY.md`. |
| Search by keyword and cite results | [2](../equivalence/targets/current/evidence.json#L1124) | Both returned the same two hits, order, scores, excerpts and line citations. |
| Search by vector or hybrid score | [8](../equivalence/targets/current/evidence.json#L1522) + [8](../equivalence/targets/current/evidence.json#L1962) | Ordered hits, scores, excerpts and citations matched for six notes, including after reopen. |
| Forget content | [1](../equivalence/targets/current/evidence.json#L1182) + [1](../equivalence/targets/current/evidence.json#L1274) | Preview left the index intact. Commit removed the section, its chunk and its full-text row. Unrelated text survived. |
| Forget a note during an index refresh | [5](../equivalence/targets/current/evidence.json#L1441) | Both found the note before deletion. Only the control remained after deletion, when the paused refresh resumed, after reopen and after rebuild. |
| Repair recall records | [1](../equivalence/targets/current/evidence.json#L1195) | Both removed one dangling entry. The second repair made no change. |
| Rank and promote a candidate | [2](../equivalence/targets/current/evidence.json#L1234) | The score and the entry written to `MEMORY.md` matched. |
| Mask a tool result | [4](../equivalence/targets/current/evidence.json#L2362) | **Accepted difference.** Only the SDK masked the registered secret in the next provider request, the reopened history and the request after reopen. |
| Publish a burst of session writes | [2](../equivalence/targets/current/evidence.json#L2654) | Both published all three messages 30 seconds after the last write. |
| Close and reopen the index | [3](../equivalence/targets/current/evidence.json#L2760) | The previous results stayed available. Both published the offline message after the next quiet period. |
| Index during an active turn | [3](../equivalence/targets/current/evidence.json#L2823) | Both deferred ordinary indexing until the turn ended. A five-minute check found continuous writes and a missed notification. |

The masking fixtures cover OpenAI Responses, OpenRouter Chat Completions, Anthropic Messages and Google Gemini. All provider callbacks ran locally. A separate SQLite connection saw writes at 0 and 3 seconds first appear at 33 seconds. A 40-second turn postponed indexing until 30 seconds after the turn ended. [Provider fixture](../equivalence/targets/current/provider-redaction.json) · [Refresh fixture](../equivalence/targets/current/forget-refresh.json) · [Search fixture](../equivalence/targets/current/retrieval.json)

The retrieval fixture uses fixed embeddings and a fixed date. Hybrid search ranked “puncture repair” first. Vector search ranked the inner-tube note first. Both kept a 30-day-old vector hit at a 0.65 threshold and displayed its decayed score of 0.5. The vector-only probe disables full-text search in OpenClaw. [Ranked outputs](../equivalence/targets/current/evidence.json#L1522)

The six safeguard scenarios use the same assertions on both systems. They cover interrupted promotion and retry, a stale writer after replacement or deletion, isolation between two users after edit and reopen, masking with pattern matching off, and a flush retry after writer exit. The separate SDK check reads the persisted tool result in a fresh process. [Interrupted write](../tests/integration/test_memory_safeguards.py#L80) · [Two stale writes](../tests/integration/test_memory_safeguards.py#L140) · [Isolation](../tests/integration/test_memory_safeguards.py#L162) · [Masking](../tests/integration/test_memory_safeguards.py#L259)

## Flush and heartbeat

The last column identifies results measured on both systems and cases that still need a comparison.

| Behavior | Passing SDK tests | Paired result or open work |
| --- | --- | --- |
| Flush before compaction | [Thresholds (123)](../tests/unit/test_memory_flush_plan.py) · [Usage (33)](../tests/unit/test_flush_runtime_accounting.py) | All 13 admission decisions matched with the same workspace permission, token count and byte size. [Boundary test](../tests/integration/test_flush_trigger_boundaries.py) |
| Write during flush | [Authority (41)](../tests/unit/test_host_flush_authority.py) · [Append (25)](../tests/unit/test_flush_exact_append.py) | Five writer calls matched on receipts, both files’ bytes, and persisted hashes, session identity and trust. Both refused a copied paragraph and a different file. A later untrusted write marked the note untrusted. [Daily writer](../tests/integration/test_flush_append_source.py) |
| Complete or retry a flush | [Completion (26)](../tests/unit/test_host_kit_flush.py) · [Cancellation (26)](../tests/unit/test_flush_execution.py) | A daily file that could not be opened consumed three attempts. Both stores skipped the fourth call, retried in the next compaction cycle and preserved the original data. A file-backed retry that only read the note and returned `NO_REPLY` succeeded without a duplicate write. [Failure and reopen](../tests/integration/test_flush_failure_source.py) |
| Migrate a heartbeat to an ordinary job | [Doctor (32)](../tests/unit/test_heartbeat_doctor_migration.py) · [Ownership (49)](../tests/unit/test_heartbeat_ownership.py) | The default monitor and task match after edits and deletion. Compare conversion of an existing monitor with a pending slot and nondefault settings. |
| Run a due job or wake a session | [Scheduling (10)](../tests/unit/test_automation.py) · [Dispatch (21)](../tests/unit/test_host_kit_heartbeat.py) | A repeated request for the same due slot matched. Compare the full run history and the restart event recipient with the scheduler off. [Due-slot comparison](../tests/integration/test_heartbeat_due_source.py) |
| Report a quiet result, alert or error | [Reply (80)](../tests/unit/test_heartbeat.py) · [Host delivery (21)](../tests/unit/test_host_kit_heartbeat.py) | Ten cases matched. A literal `NO_REPLY` reached delivery. A terminal silence flag or a successful `no_change` suppressed it. Failed and unfinished turns preserved the last meaningful result. [Delivery and saved state](../tests/integration/test_automation_result_source.py) |

With a 128,000-token window, both systems admitted a flush at 104,000 tokens or 2,048 transcript bytes, including equality. They skipped a read-only workspace and an already-flushed cycle even when both limits were reached. Without usage, only the byte limit triggered a flush. An incognito key or entry flag excluded the session before reading its transcript. The SDK also checks both on an explicit host flush. The fixture supplies the size and workspace permission at the runtime boundary. [Inputs and expected decisions](../tests/integration/test_flush_trigger_boundaries.py)

The source check passed for the default flush token margin, one daily-file prompt instruction and two storage format identifiers. Runtime flush policy includes a private maintenance conversation and an append-only daily note. [Source check](../tests/integration/test_extracted_upstream_constants.py) · [Flush contract](https://github.com/openclaw/openclaw/blob/v2026.12.4/docs/concepts/memory.md#automatic-memory-flush)

Use `memory_core.heartbeat_retirement.retire_heartbeat(FileAutomationStore(workspace))` to move a checklist and its tasks to ordinary jobs. On the same one-hour task, both systems preserved the checklist, SHA-256 and scratch revision 2. They created a 30-minute monitor and scheduled the task one millisecond after migration. Both jobs used the owner session, immediate wake mode and owner delivery. The phase and next slot matched the state-directory seed rule. Disabling, renaming and deleting these jobs survived a second migration and reopen. [Paired migration](../tests/integration/test_heartbeat_migration_source.py)

Both systems rejected the early request, admitted the task once in the owner session, rejected a concurrent request as already running and rejected the settled slot as no longer due. The saved success and next one-hour slot matched on reopen. The SDK host reserves an admitted session with `claim_session_job` and settles its receipt with `complete_claimed_job`. [Due-slot comparison](../tests/integration/test_heartbeat_due_source.py)

OpenClaw schedules periodic checks as ordinary automation jobs. Doctor converts existing monitors. Event and restart follow-ups use the original session. The SDK also exposes dedicated heartbeat prompt and task calls. A passing SDK task test alone cannot establish equivalent ordinary-job execution. [OpenClaw migration and delivery](https://github.com/openclaw/openclaw/blob/v2026.12.4/docs/gateway/heartbeat.md) · [SDK dispatch](../tests/unit/test_host_kit_heartbeat.py#L299)

| OpenClaw tests run separately | Result |
| --- | --- |
| [Flush plan](https://github.com/openclaw/openclaw/blob/v2026.12.4/src/auto-reply/reply/memory-flush-plan.test.ts), [private session](https://github.com/openclaw/openclaw/blob/v2026.12.4/src/auto-reply/reply/memory-flush-session.test.ts), [append rules](https://github.com/openclaw/openclaw/blob/v2026.12.4/src/agents/agent-tools.memory-flush-append-write.test.ts) | 25 passed (5, 4, 16 by file). |
| [Scratch migration](https://github.com/openclaw/openclaw/blob/v2026.12.4/src/commands/doctor-heartbeat-scratch-migration.test.ts), [task migration](https://github.com/openclaw/openclaw/blob/v2026.12.4/src/commands/doctor-heartbeat-task-migration.test.ts), [migrated job execution](https://github.com/openclaw/openclaw/blob/v2026.12.4/src/cron/isolated-agent.heartbeat-migration.test.ts) | 50 passed (26, 23, 1 by file). |

### Flush write after a lost acknowledgement

Each system started with the same 16-byte daily note. The first process exited after the write and before it acknowledged completion. A fresh process retried the identical line. A third process wrote a different fact.

| Attempt | SDK before fix (`5c281c3`) | SDK fix (`1c3612d`) | OpenClaw (`ba32dcf`) |
| --- | --- | --- | --- |
| Write the first fact | Accepted, 40 bytes | Accepted, 40 bytes | Accepted, 40 bytes |
| Retry the first fact | Accepted twice, 64 bytes | Rejected, one copy, 40 bytes | Rejected, one copy, 40 bytes |
| Write a different fact | Two originals and one new fact, 88 bytes | One of each, 64 bytes | One of each, 64 bytes |

On merged SDK `474b9e5` and OpenClaw, the retry instruction and file bytes matched after each call. The paired test runs in the reference workflow. A separate SDK test covers retrying index publication. [Paired test](../tests/integration/test_memory_safeguards.py#L295) · [Fix and results](https://github.com/DorukhanArslan/memory-core/pull/72) · [SDK publication retry](../tests/unit/test_host_kit_flush.py#L250)

### Cancel a flush and reopen the session

| When the owner cancels | Daily note on reopen | Public history | Flush state |
| --- | --- | --- | --- |
| Before the write | Original 16 bytes | Original user message and reply | Cycle 2, one prior failure |
| After the write returns, before completion | Original note and one new line, 40 bytes | Original user message and reply | Cycle 2, one prior failure |

The SDK reported a cancelled flush. OpenClaw returned `failed`. Both admitted a retry in the same cycle after a process restart. After an acknowledged write the retry read the saved line, returned `NO_REPLY` and marked the same cycle successful with the original bytes. A retry without a prior write also completed silently. This comparison uses a local model and covers two cases outside the 54 observations. [Paired test](../tests/integration/test_flush_cancel_reopen.py) · [Reference run](https://github.com/DorukhanArslan/memory-core/actions/runs/48557885447)

Under foreground compaction pressure, both systems waited for the private checkpoint. Cancelling the owner before the write or after its receipt stopped compaction. The SDK kept the queued input and stored no new summary. After a completed checkpoint, OpenClaw reached the compactor and the SDK committed one summary with the new input. The OpenClaw probe stops at compactor entry. [SDK admission cases](../tests/integration/test_queued_checkpoint_recovery.py) · [OpenClaw probe](../tests/integration/openclaw_flush_cancel.probe.ts)

### Keep private sessions out of daily notes

On a reset, OpenClaw skips capture when the session key is incognito or the ending entry carries the incognito flag. The SDK applies the same check before reading a transcript. Both systems kept the private cases out of daily notes and the next startup prelude. The public control produced identical file names, bytes and startup text. The reopened SDK index returned the public note. [Paired reset test](../tests/integration/test_session_memory_reset_source.py)

## Other open comparisons

| Behavior | Current evidence | Missing result on the same input |
| --- | --- | --- |
| Start a turn and save the ending session | [Bootstrap budgets (25)](../tests/unit/test_bootstrap_budget.py) · [New session (9)](../tests/unit/test_host_kit_new_session.py) | Six workspace cases and two daily-note budgets matched. Both systems saved the same ordinary reset note and first-turn text and skipped both private captures. [Workspace comparison](../tests/integration/test_bootstrap_workspace_source.py) · [Reset comparison](../tests/integration/test_session_memory_reset_source.py) |
| Admit a session and read its transcript | [Visibility (16)](../tests/unit/test_session_visibility.py) · [Incognito (3)](../tests/unit/test_incognito_corpus_admission.py) · [Archives (6)](../tests/unit/test_session_archive_codec.py) | Eight cases returned the same ordered hits from live sessions and a supplied archive inventory. Each self-scoped caller saw only authorized transcripts. A wrong recall anchor and a shared group alias returned no private recall. Index admission and archive storage still need comparison. [Session visibility](../tests/integration/test_session_visibility_source.py) |
| Recover a queued turn or compact under pressure | [Queue (3)](../tests/integration/test_queued_checkpoint_recovery.py) · [Compaction (9)](../tests/unit/test_preemptive_compaction.py) · [Replay (4)](../tests/unit/test_compaction_replay.py) | Sixteen compaction inputs across OpenAI Responses, OpenRouter, Anthropic and Gemini matched on call IDs, ordered receipts and zero executions. A pending allowed call received a synthetic interruption receipt. Compare queue order after interruption and the overflow decision. [Provider replay](../tests/integration/test_compaction_routes_source.py) |
| Read and search at API boundaries | [Get (12)](../tests/unit/test_get_contract.py) · [Search (18)](../tests/unit/test_search_contract.py) · [Deadline (16)](../tests/unit/test_search_deadline_contract.py) | Ten read cases matched, including a denied file, a missing note, UTF-16 paging and an invalid line count. At the 30-second search deadline both returned only retained memory-file hits, excluded chat history and allowed immediate retry. An ordinary provider failure blocked only the affected owner until 60,000 elapsed milliseconds, even after a citation change or wall-clock jump. [Reads](../tests/integration/test_memory_get_source.py) · [Search](../tests/integration/test_search_deadline_source.py) |
| Rank and record a recall | [Project and importance (7)](../tests/unit/test_importance_project_host.py) · [Diversity (19)](../tests/unit/test_mmr.py) · [Recall owner (15)](../tests/unit/test_search_recall_owner.py) | Eight ranking settings matched on full candidate and selected rows, including scores, dates, project keys, diversity and lexical fallback. Independent workspaces recorded the same source ranges and recall events in the [recall lifecycle](../tests/integration/test_recall_lifecycle_source.py). [Hybrid ranking](../tests/integration/test_hybrid_ranking_source.py) |
| Build and refresh the index | [Chunking (2)](../tests/unit/test_chunking.py) · [File watcher (8)](../tests/unit/test_managed_memory_watcher.py) · [Index recovery (29)](../tests/unit/test_managed_index.py) | Eight text and curated chunking cases matched, including Unicode, CRLF, overlap and entry line spans. An explicit refresh after create, edit, rename and delete produced identical committed rows and keyword hits. Reopening preserved them. Watch-only timing, cancellation and interrupted rebuild remain open. [SQLite comparison](../tests/integration/test_index_file_source.py) |
| Select or recover an embedding provider | [Policy (28)](../tests/unit/test_embedding_policy.py) · [Cache (57)](../tests/unit/test_embedding_cache.py) · [Switches (15)](../tests/unit/test_flags.py) | The SDK requires a provider when vector search is enabled. Across five index opens, both reused a valid vector, regenerated a wrong-size cache row and called the new model once. The fixture retains published cache duplicates to inspect the same row. Automatic fallback and explicit provider failure still need comparison. [Cache comparison](../tests/integration/test_embedding_cache_source.py) |
| Consolidate, promote and forget | [Dream phases (6)](../tests/parity/test_dreaming_parity.py) · [Promotion (29)](../tests/unit/test_promotion_ranking_options.py) · [Forget (18)](../tests/unit/test_forget_and_fence.py) · [Budgets (9)](../tests/unit/test_memory_budget.py) | Ten steps matched for daily and grounded signals, shared claim trust, stored citations and recall events across two workspaces. Forget removed both entries traced to the owner. A retry from that source and a second forget preserved the peer’s entry. Phase reports, promotion budgets and other derived artifacts remain open. [Paired lifecycle](../tests/integration/test_recall_lifecycle_source.py) · [Two-process publication](../tests/integration/test_recall_concurrent_publication.py) |
| Apply trust and redaction policies | [Trust (7)](../tests/unit/test_turn_trust.py) · [Write policy (5)](../tests/unit/test_host_curation_trust.py) · [Masking (17)](../tests/unit/test_redact_policies.py) | Compare write denial after an untrusted result and pattern-based masking in transcripts and errors. The accepted difference above covers registered tool output on four routes. |

Both archive readers returned the exact JSONL bytes for plain text, a single compressed frame, joined frames and a compressed empty input. Both rejected an interrupted final frame. The source files stayed byte-identical. [Archive comparison](../tests/integration/test_archive_read_source.py)

### Managed dreaming

Seven trigger cases and five full sweeps matched. An ordinary message could not start a sweep. A trusted heartbeat could start one without a pending queue entry. Light, REM and deep shared one diary entry. Both systems preserved an existing note at a 120-character budget, excluded an untrusted daily note and kept the light-phase diary when the REM report failed. The comparison checks the model request, phase signals, source note, diary and reports. [Paired sweep](../tests/integration/test_managed_dreaming_source.py)

## Reference features and release boundaries

| Feature | SDK 0.2.0 evidence and boundary |
| --- | --- |
| Standing intents | OpenClaw provides a built-in `intent` tool to create, list and cancel event-conditioned reminders. Its [20 tests](https://github.com/openclaw/openclaw/blob/v2026.12.4/extensions/memory-core/src/standing-intents.test.ts) passed. The SDK [tool inventory](../tests/unit/test_host_kit_tools.py#L267) has no corresponding tool. Implementation and a shared test are open. |
| Automatic pre-reply recall | OpenClaw documents [trusted trigger recall](https://github.com/openclaw/openclaw/blob/v2026.12.4/docs/concepts/memory-search.md#rule-based-trigger-recall) and [automatic project recall](https://github.com/openclaw/openclaw/blob/v2026.12.4/docs/concepts/memory.md#memory-tools). The SDK [pre-turn test](../tests/unit/test_host_kit_before_turn.py#L194) expects no search hits in the prompt. Startup filtered project-tagged entries from MEMORY.md and USER.md on both systems. Global, single-project, shared and invalid entries matched with zero, one and two active keys. [Paired prompt cases](../tests/integration/test_bootstrap_workspace_source.py). Explicit project search has SDK tests. Automatic injection and its time budget have no paired result. |
| Optional retrieval modes | The Markdown comparison covers SQLite text and fixed text embeddings. OpenClaw also offers [CJK trigram search](https://github.com/openclaw/openclaw/blob/v2026.12.4/docs/concepts/memory-builtin.md#what-it-provides) and [image and audio embeddings](https://github.com/openclaw/openclaw/blob/v2026.12.4/docs/concepts/memory-search.md#multimodal-memory). SDK tests cover [text retrieval](../tests/unit/test_flags.py) and [extra-path discovery](../tests/unit/test_storage_boundaries.py#L82). Neither feature has an end-to-end comparison. |
| Python interfaces | [Curation (7)](../tests/unit/test_curation_memory.py), [Opt-in subject promotion (5)](../tests/unit/test_live_subject_consolidation.py) and [LangGraph (48)](../tests/unit/test_langgraph_adapter.py) cover Python integrations. [Streaming (48)](../tests/unit/test_live_sdk.py) covers the live API. Their test counts do not contribute to the 54 observations. |
| Host and other backends | The SDK supplies the daily-file flush. Custom memory plugins in OpenClaw can supply their own lookup and persistence tools. The host owns model calls, timer wakeups and channel transport. Dispatch decisions, saved state and memory files are in scope. Gateway administration, PostgreSQL and optional plugins such as Memory Wiki are outside the Markdown/SQLite comparison. [Host contract](host_kit.md) · [OpenClaw engines](https://github.com/openclaw/openclaw/blob/v2026.12.4/docs/concepts/memory.md#memory-engines) |

## Reproduce the results

- **Paired observations.** Run **Current OpenClaw memory comparison** in GitHub Actions. It pins the checkout, npm archive and Node 24.22.1. In smoke mode, exit 0 allows the four exact masking differences. Exit 1 means an unexpected result. Exit 2 means a setup or measurement error. The full check returns 1 while coverage is incomplete. [Workflow](../.github/workflows/equivalence-december.yml)
- **Python and source checks.** With that checkout installed and pinned Node on `PATH`, run `OPENCLAW_ORACLE_REPO=/path/to/openclaw uv run --frozen pytest -q` from the SDK checkout. The recorded run used Python 3.12.14 without live credentials on 2026-12-10. The package workflow omits the source checkout. [Package checks](https://github.com/DorukhanArslan/memory-core/actions/runs/48555372862)
- **OpenClaw tests.** In the pinned checkout, run `node node_modules/vitest/vitest.mjs run` followed by the linked TypeScript test paths for flush, heartbeat or standing intents.
- **Live SDK recall and embeddings.** On 2026-12-12, merged SDK [`1406e67`](https://github.com/DorukhanArslan/memory-core/commit/1406e67944079fa89ff140a7d1e5839ad9de6c1b) used OpenRouter. With `openai/gpt-4.1-mini`, one agent saved a codename and a fresh agent found it with source lines. With `openai/text-embedding-3-small`, a query returned the indexed note. Both tests passed. [Agent test](../tests/integration/test_langgraph_agent_live.py) · [Embedding test](../tests/integration/test_openai_embedding_live.py)
