# OpenClaw v2026.12.3 memory equivalence

**The historical comparison verified 59 of 128 conditions on the fixed checklist.** Of the 919 cases in the combined run, 899 matched and one produced a behavioral difference. The remaining 19 unscored cases called a function removed in the December release, so they could not be measured. The living checklist tracks the current release and product status. [Living compatibility checklist](parity-completion-checklist.md) · [All 128 conditions](https://github.com/DorukhanArslan/memory-core/blob/d47254724413848ada25667f55b98d4e6ae4c68d/independent-review/december-2026/durum.md) · [Measurement report](https://github.com/DorukhanArslan/memory-core/blob/751d9748afd70afaddd5c2d1d4dbc294f6596832/independent-review/december-2026/comparison.json)

The independent September result was **125/128**. The December comparison used the same set of 1,674 inputs and the same scope. The 59/128 result applies to SDK commit `f5d02637` and OpenClaw `v2026.12.3`. Four additional checks passed and are counted separately from the 1,674 cases. [Verified release](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/release-auth.json)

## Observed behavior

| Behavior | Result for v2026.12.3 |
| --- | --- |
| Close two conversations concurrently | Both notes were saved with the correct conversation sources. When another application had already claimed a filename, each conversation found an alternative. When the destination became occupied after name selection, OpenClaw’s file writer rejected the write. This last case was measured directly at the file writer. |
| Search for different Unicode spellings of the same word | Search found the note with either a precomposed accented letter or a letter followed by a combining mark. |
| Open an oversized startup file | The model received a truncation warning on every startup. Reopening the same file without edits produced no second warning in the application log. |
| Rank search results | When a keyword matched a note, the SDK also used the note’s actual vector score if available. The comparison checked both result fields and ordering. |
| Refresh a search index | After publication, a second reader saw the new index. When publication was interrupted, both implementations retained the same index and data. |
| Read specific lines | The tool returned the same requested lines and continuation position in all 70 cases. |
| Track how often a note is retrieved | Repeated retrieval on different days confirmed the score and thresholds used to select a note for promotion to durable memory. |
| Search by exact filename | Searching for `memory/kitaplar.md` returned only that file. Searching for the fixture term `kitaplar` also found a second note containing the word. |
| Promote a note to durable memory | Both implementations stopped the write if the source text changed at the last moment. An existing note was never added twice. |
| Merge existing and new notes | Seven cases matched for adding, merging, replacing an older note, and preserving a last-minute edit. |
| Select notes in the background | Both implementations selected the same notes in seven scenarios. Written files, events, and note state matched at ten checkpoints. |
| Refresh search after a note changes | Adding, editing, renaming, deleting, and reopening notes produced matching results. After refreshing an old index, search retrieved a heading together with its long paragraph. |
| Track which part of a note changed | Editing one section updated its date. An unchanged section retained its original date and source. |
| Forget notes from one conversation | Previewing, deleting, and repeating the deletion matched across three cases. A note belonging only to B survived deletion of conversation A. The second deletion removed zero records. |
| Close and reopen a conversation | Prior messages, their order, and search results matched across two reopens. The private conversation was readable only in the original process. It was absent from disk and from the reopened search index. |
| Reprocess a forgotten conversation | A and B were both available after the preview. After forgetting A and reopening the records, both memory operations excluded A. B remained available throughout. |
| Include conversation history in search | With five results requested, both the December SDK profile and OpenClaw considered up to 200 candidates. Results, ranking, and scores matched in two cases. [Both search measurements](https://github.com/DorukhanArslan/memory-core/blob/07927fe9a2c4df81696cc5b465dc1d71a45f234a/independent-review/december-2026/session-search-window.json) |
| Prepare a daily note when a conversation fills up | The legacy usage counter alone did not trigger note preparation. Both implementations began preparation once the conversation grew large enough. All 55 scenarios matched and both conditions passed. A separate check showed that both stopped after three failed attempts and retried in the next cycle. |
| Repair damaged memory records | Repair corrected stale index text and an incorrect source link. It removed a record whose source had disappeared and preserved timestamps on healthy records. A second repair produced the same result on both sides. Nine original cases satisfied two conditions. [Nine-case report](https://github.com/DorukhanArslan/memory-core/blob/751d9748afd70afaddd5c2d1d4dbc294f6596832/independent-review/december-2026/repair-nine.json) |

## Open conditions

**The fixed checklist has an upper bound of 94/128 for this release.** The release conflicts with the required behavior of at least 31 conditions. For example, the old test requires one model call for an oversized message. The December release detects that the message will not fit and stops before making the call. Three other conditions have no registered cases. [31 conflicts, three conditions without cases, and their sources](https://github.com/DorukhanArslan/memory-core/blob/d47254724413848ada25667f55b98d4e6ae4c68d/independent-review/december-2026/sabit-liste-hesabi.md)

- **Secrets in conversation records.** In a synthetic example, the December release passed a secret from a tool response to both the model and the transcript. The SDK masked it. Across six logging formats, 467 of 468 cases matched. [Observations](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/redaction.json)
- **Automated maintenance and user isolation.** In a shared installation, OpenClaw’s repair command modified records for both users. The SDK modified only the selected user’s records. Storage and migration outcomes matched in 24 of 39 cases. [Maintenance results](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/heartbeat.zip)
- **Recovery after a write failure.** Six of seven saved conversation histories yielded the same files, sources, and search results. The seventh case injects a write error on the old connection. The December release performs that write on a different connection. [Seven history results](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/reset-and-recovery.tar.gz)
- **Damaged archives and new workspaces.** The messages sent to the model differed for eight damaged conversation histories. When opening a new workspace, OpenClaw created three files from new templates. [Conversation history](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/history-repair.json) · [Workspace templates](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/workspace-templates.json)
- **Long conversations and the search index.** When input exceeded the model’s per-request capacity, the number of requests differed. OpenClaw used the embeddings written to the index to evict certain cache entries. The SDK retained them. [Long conversations](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/context-overflow.json) · [Search index](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/embedding-cache.json)
- **Search index configuration.** In a separate measurement, 76 of 79 cases matched. For three records with no model name, OpenClaw stopped with an error and the SDK returned a result describing the problem. [Index results](https://github.com/DorukhanArslan/memory-core/blob/3d0419b71d43d4ccbfd9903578c43de680a8cc1a/independent-review/december-2026/index-identity-after-upgrade.json)
- **Remaining conditions.** The open-items list records the observation and missing evidence for each condition. Completion requires 128/128 conditions and 1,674/1,674 case matches on the same product version, with zero blocked cases or unresolved in-scope differences. [Open items](https://github.com/DorukhanArslan/memory-core/blob/d47254724413848ada25667f55b98d4e6ae4c68d/independent-review/december-2026/acik-kosullar.md) · [Full scope](../equivalence/scope.json)

The first combined run verified 26 conditions. The next run recorded three database-open errors and verified 30 conditions. The affected cases completed after adopting the release’s initialization order for storage and the clock. The earlier run did not capture the precise cause of the three errors. [Initial 30-condition record](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/run-30.json) · [35-condition record](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/run-35.json)

## Reproduce the December comparison

Use Node **24.22.1**, npm and the frozen Python development environment. This example prepares a disposable directory on Linux. It downloads the pinned release and dependencies once. Subsequent runs can reuse them. The September comparison remains available with `--target v2026.9.9` and its existing setup.

```bash
scratch=$(mktemp -d)
git clone --depth 1 --branch v2026.12.3 https://github.com/openclaw/openclaw.git "$scratch/upstream"
mkdir "$scratch/runtime"
gzip -dc equivalence/targets/december_2026/npm-lock.json.gz > "$scratch/runtime/package-lock.json"
echo '{"private":true,"dependencies":{"openclaw":"2026.12.3"}}' > "$scratch/runtime/package.json"
npm ci --prefix "$scratch/runtime" --cache "$scratch/npm-cache" --ignore-scripts --no-audit --no-fund
npm pack openclaw@2026.12.3 --cache "$scratch/npm-cache" --pack-destination "$scratch" --ignore-scripts
uv run --frozen python scripts/check_equivalence.py --target v2026.12.3 \
  --reference "$scratch/upstream" --node "$(command -v node)" \
  --dependencies "$scratch/npm-cache" --release-runtime "$scratch/runtime/node_modules/openclaw" \
  --release-archive "$scratch/openclaw-2026.12.3.tgz" --report "$scratch/result.json"
```

Exit code 0 means the full gate passed, 1 means a completed measurement has open conditions, and 2 means setup or evidence failed. The JSON summary identifies the measured SDK commit and tree, target, case outcomes, all 128 conditions and the content hash of the companion archive. The archive contains inputs and both complete responses. The release is pinned to source `c690870c055d6fa0c7b421b5e95ed207b2f79704`. [Reference](../equivalence/targets/december_2026/reference.json) · [Release provenance](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/release-auth.json)
