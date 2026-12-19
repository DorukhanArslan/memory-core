# OpenClaw compatibility for SDK 0.2.0

The reference is OpenClaw **v2026.12.4**, commit `ba32dcf`. This release covers Markdown memory, the SQLite index and the session behavior a Python host can observe. The host supplies the model, caller identity and channel transport. The current checkout adds an [optional scheduler](host_kit.md#run-heartbeat-checks) for periodic wakeups. [Reference pin](../equivalence/reference.json)

The baseline measures 54 outputs on identical inputs. **50 matched and four showed the SDK’s stronger tool-result masking.** The release comparison also runs the suites below. It records each case, both source identities and the final result. A missing or skipped suite, failed case or unexpected observation prevents a pass. [Baseline outputs](../equivalence/targets/current/evidence.json) · [Release suites](../equivalence/targets/current/coverage.py)

## Behavior and evidence

| Behavior | What the tests check |
| --- | --- |
| Session history and reset | Overlapping readers see the same messages after reopen. A system restart retains the settled child reply. All three reset modes select the expected instructions. Private chats leave no daily note. [History](../equivalence/targets/current/evidence.json) · [Reset prompts](../tests/integration/test_session_reset_prompt_source.py) · [Private capture](../tests/integration/test_session_memory_reset_source.py) |
| Session and archive access | Caller identity limits live and archived results. Incognito rows stay out of the persistent index after reopen. Both readers preserve plain and compressed JSONL bytes and reject a truncated frame. [Visibility](../tests/integration/test_session_visibility_source.py) · [Private index](../tests/integration/test_private_index_source.py) · [Archive reader](../tests/integration/test_archive_read_source.py) |
| Foreground turns and compaction | A cancelled writer settles before the next caller starts. A withdrawn caller gets no turn. Completed tool calls keep their receipts on four provider routes. A pending allowed call receives an interruption result. Compaction executes no tool. [Queue](../tests/integration/test_foreground_admission_source.py) · [Provider replay](../tests/integration/test_compaction_routes_source.py) |
| Oversized requests | At the buffered context limit, the host reports whether fixed instructions or the new message fills the window. It counts tool results received between response fragments and discards stale totals after an empty CLI usage record. After a tool action, a retry can continue from the transcript. [Fixed and pending limits](../tests/integration/test_overflow_limits_source.py) · [Durable admission](../tests/integration/test_queued_checkpoint_recovery.py) |
| Workspace and project memory | Startup selects eligible files and project keys. Trusted indexed project facts reach the owner’s model request with citations. One second, 600 UTF-16 units per entry and 2,000 units per section bound the lookup. A late result leaves the transcript untouched. [Startup](../tests/integration/test_bootstrap_workspace_source.py) · [Pre-reply lookup](../tests/integration/test_pre_reply_project_source.py) |
| Reading and search | File denial, missing notes, UTF-16 paging, ranked hits, citations and score thresholds agree. At the search deadline, retained file hits remain available. Keyword, vector and hybrid fixtures cover reopen, diversity, dates and project keys. [Reads](../tests/integration/test_memory_get_source.py) · [Deadline](../tests/integration/test_search_deadline_source.py) · [Ranking](../tests/integration/test_hybrid_ranking_source.py) |
| Index refresh and deletion | The watcher publishes creates, edits, renames and deletes. A failed rebuild preserves the previous revision. A note deleted during refresh stays absent after resume, reopen and rebuild. Session writes become searchable after 30 quiet seconds. [Watcher](../tests/integration/test_index_watch_source.py) · [Rebuild](../tests/integration/test_index_rebuild_recovery_source.py) · [Chunking](../tests/integration/test_index_file_source.py) · [Recorded outputs](../equivalence/targets/current/evidence.json) |
| Embeddings | Without a provider, automatic search can use the published keyword index for the same owner and source hashes. Explicit vector search requires a provider. Reopen restores vector search. Valid cached vectors survive a refresh. A model or dimension change requires new vectors. [Availability](../tests/integration/test_provider_selection_source.py) · [Cache](../tests/integration/test_embedding_cache_source.py) |
| Recall, promotion and forget | Signals, citations, project trust and deletion agree across two workspaces. Concurrent publication preserves both writers. Dreaming checks triggers, diary and phase reports, promotion limits, untrusted notes and partial failure. [Recall](../tests/integration/test_recall_lifecycle_source.py) · [Concurrent writers](../tests/integration/test_recall_concurrent_publication.py) · [Dreaming](../tests/integration/test_managed_dreaming_source.py) |
| Write authority and masking | After a network result, later writes carry untrusted provenance. Both implementations refuse a write to a disallowed file. Interrupted writes, isolated workspaces and masked diagnostics have regression tests. [Write policy](../tests/integration/test_turn_trust_masking_source.py) · [Data safeguards](../tests/integration/test_memory_safeguards.py) |
| Standing reminders | People who share an agent can list and cancel each other’s reminders after reopen. Other agents cannot. By default, only the creator’s messages trigger the reminder. Tests also cover cooldown, expiry and CJK text. [Lifecycle](../tests/integration/test_standing_intents_source.py) · [Caller identity](../tests/unit/test_standing_intent_host.py) |

## Flush and heartbeat

| Behavior | What the tests check |
| --- | --- |
| Flush admission | With a 128,000-token window, 104,000 tokens or 2,048 transcript bytes trigger a flush. Equality counts. Private sessions, read-only workspaces and completed cycles skip it. [Thresholds](../tests/integration/test_flush_trigger_boundaries.py) |
| Flush write and retry | Only an allowed daily file can change. A lost acknowledgement leaves one copy after retry. Three failures exhaust the cycle. Cancellation before or after the write preserves the appropriate bytes and keeps private work out of chat history. [Append](../tests/integration/test_flush_append_source.py) · [Failure](../tests/integration/test_flush_failure_source.py) · [Cancellation](../tests/integration/test_flush_cancel_reopen.py) |
| Scheduled jobs | Migration preserves monitor ownership, timeouts and queued slots at seven and 30 minutes. A due slot admits one turn. Quiet, delivered and failed results retain their delivery state after reopen. [Migration](../tests/integration/test_heartbeat_migration_source.py) · [Due slot](../tests/integration/test_heartbeat_due_source.py) · [Delivery](../tests/integration/test_automation_result_source.py) |
| Heartbeat policy (current checkout) | With `idleOnly`, a check waits for active turns and jobs on the same agent. Active hours cover overnight windows and both occurrences of a repeated hour. Direct cron delivery suppresses a lone `NO_REPLY` and keeps `HEARTBEAT_OK`. [Admission and replies](../tests/integration/test_heartbeat_policy_source.py) |
| Run history | Repeated completion creates one record. Session-scoped reads return newest first. Maintenance expires a run at seven days and retains at most 2,000 per job. [History and retention](../tests/integration/test_ordinary_job_history_source.py) |
| Restart recipient | With recurring jobs disabled, OpenClaw handed the event to the authorized original chat once. It skipped a principal without run authority. The SDK host supplies the captured identity. A second request with the same ID made no model call. The parent, recent chat and a removed session received no reply. The reference probe ends at session handoff. [Restart comparison](../tests/integration/test_restart_recipient_source.py) |

## Release boundaries

- **Project visibility.** The SDK checks complete entries in `MEMORY.md` and `USER.md` before it shortens the prompt. With a 300-character limit, OpenClaw cut out the project marker and showed part of a restricted entry from each file. The SDK hid both entries and kept the shared text. [Truncation test](../tests/integration/test_bootstrap_workspace_source.py)
- **Registered secrets.** OpenAI Responses, OpenRouter, Anthropic and Gemini kept the original tool output in the reference fixture. The SDK masked it in the next request, reopened history and replay. These are the four accepted baseline differences. With a custom logging pattern, both masked the error. The SDK also masked user and assistant transcript text. [Registered secrets](../equivalence/targets/current/provider-redaction.json) · [Custom patterns](../tests/integration/test_turn_trust_masking_source.py)
- **Flush status.** The SDK reports owner cancellation as cancelled. OpenClaw reports failed. Both permit retry in the same cycle. In the foreground cancellation probe, OpenClaw is observed up to compactor entry. The SDK test also inspects the committed summary. [Cancellation and reopen](../tests/integration/test_flush_cancel_reopen.py) · [Checkpoint persistence](../tests/integration/test_queued_checkpoint_recovery.py)
- **Retrieval options.** The SDK supports the default SQLite text tokenizer and text embeddings. Eleven multilingual searches agree before and after reopen. Six interior substrings require OpenClaw’s optional trigram tokenizer. Trigram, image and audio embeddings, and the separate Active Memory trigger plugin are outside 0.2.0. Built-in project recall is covered above. [Text search](../tests/integration/test_cjk_retrieval_source.py) · [Trigger policy](../tests/integration/test_optional_trigger_source.py)
- **Host services.** The Python host selects an embedding provider when it opens a workspace. OpenClaw gateway administration, automatic provider credential discovery, optional plugins, PostgreSQL and import of pre-December cron databases are outside this release. [Host integration](host_kit.md)

## Reproduce

Run **Current OpenClaw memory comparison** with the full option. Download `current-memory-comparison/comparison.json` from the run. It contains the measured outputs, test names and release verdict for the selected commit. [Workflow](../.github/workflows/equivalence-december.yml) · [Release procedure](release.md)

The live test uses OpenRouter. On SDK [`1406e67`](https://github.com/DorukhanArslan/memory-remains/commit/1406e67944079fa89ff140a7d1e5839ad9de6c1b), `openai/gpt-4.1-mini` saved a codename and a fresh agent retrieved it with source lines. A query with `openai/text-embedding-3-small` returned the indexed file. The release run records both models against the final commit. [Agent](../tests/integration/test_langgraph_agent_live.py) · [Embeddings](../tests/integration/test_openai_embedding_live.py)

## Local search latency

A running Python app called SDK 0.2.0 directly or sent JSON over pipes to a persistent Node.js process running OpenClaw v2026.12.4. Both used SQLite keyword search on the same 1,000 short Markdown files. Each query had one match. The probe checked the snippet, citation and four source lines on both sides.

| First use, median of five trials | SDK in Python | OpenClaw from Python |
| --- | ---: | ---: |
| Load the tools and open the workspace | 446 ms | 4,607 ms |
| Build the first index | 310 ms | 7,874 ms |
| Run the first search on that index | 6.83 ms | 750 ms |

The Python app was already running. The first row includes starting the Node.js process, loading the packaged memory tools and opening the memory manager. It excludes the OpenClaw CLI and Gateway. The probe times each phase separately.

| Warm operation, median in ms | SDK in Python | Inside OpenClaw | OpenClaw from Python |
| --- | ---: | ---: | ---: |
| Search | 5.22 | 3.75 | 4.14 |
| Read cited lines | 0.40 | 1.56 | 2.84 |
| Search then read | **5.67** | **5.47** | **7.14** |

OpenClaw searched faster. The SDK read the file faster and avoided two round trips. For each pair, we subtracted the time inside the OpenClaw tools from the time seen by Python. The median difference was **1.57 ms**. This includes JSON handling, pipe I/O and scheduling. We calculated each median from individual samples.

These numbers cover this workload only. We used no embeddings, model calls or network services.

<details>
<summary>Reproduce the measurement</summary>

We used CPython 3.12.14 and Node.js 24.22.1 on Linux x86-64 with an AMD EPYC 9V74 and a four-CPU quota. The [Python probe](../equivalence/targets/current/latency.py) and [Node.js worker](../equivalence/targets/current/latency.mjs) alternate the order of the two implementations. Each of five trials starts with empty indexes, discards the first pair and ten warmups, then measures 100 pairs. The JSON contains all 500 pairs and separate setup times.

Run from the repository root with Node.js 24.22.1, npm and uv installed.

```sh
runtime=$(mktemp -d)
gzip -dc equivalence/targets/current/npm-lock.json.gz > "$runtime/package-lock.json"
echo '{"private":true,"dependencies":{"openclaw":"2026.12.4"}}' > "$runtime/package.json"
npm ci --prefix "$runtime" --ignore-scripts --no-audit --no-fund
uv run --isolated --no-project --python 3.12.14 --with memory-remains==0.2.0 \
  python equivalence/targets/current/latency.py node "$runtime/node_modules/openclaw" > latency.json
```

</details>
