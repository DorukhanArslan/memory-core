# OpenClaw v2026.12.3 memory comparison

**The December comparison verified 59/128 conditions.** Of 919 original inputs, 899 matched, one transcript differed, and 19 direct calls to a removed helper were blocked. All four additional controls passed. [Türkçe 128 koşul](durum.md) · [Open work](acik-kosullar.md) · [Comparison](comparison.json) · [Installed wheel](wheel.json)

All nine original repair scenarios matched in the new combined run, including a repeated repair. The physical observations cover seven artifact histories and two search-index histories. [Previous 57-point run](run-57.json)

A separate September check on the current SDK matched all seven query-sync histories with the validator from the original 125-point run. The December score remains 59/128. [Seven-case receipt](september-query-sync-seven.json) · [Original validator](https://github.com/DorukhanArslan/memory-core/commit/1620af4b01a5346c57c7893373fed45aa3b094a5)

[Follow-up observations](after-57/README.md) · [Maximum of 94/128 under the frozen catalog and acceptance rules](sabit-liste-hesabi.md)

Since the [55-point comparison](run-55.json), all 55 registered flush-trigger scenarios matched. A current-counter retry control also matched across three failed attempts, a pause, and a new cycle. The 19 blocked direct helper calls have no assigned points.

Since the [54-point measurement](run-54.json), both December replay consumers excluded the forgotten conversation after reopening persisted state and kept the independent conversation eligible. This verified the remaining forget-lineage condition.

Two ordinary searches also confirmed that the December SDK forwards a 200-candidate limit when session history is included. The separate comparison covers the returned search details and two forget reports. [Search observations](session-search-window.json) · [Release record](search-window-native.json.gz) · [SDK record](search-window-sdk.json.gz)

At least 19 fixed conditions conflict with the observed release. [Frozen criteria and witnesses](frozen-criteria-index.json)

Both durable-session conditions passed after the [52-point forget measurement](run-52.json). An ordinary conversation retained its messages, order and search results across two restarts. The private conversation was readable during the first process and absent from persistent records and the reopened search index. Each product used three fresh processes per history.

Since the [51-point run](run-51.json), all three original forget cases matched on preview, deletion and repeat. The comparison checked each report, the remaining notes and the stored deletion records. Replaying a forgotten conversation is a separate condition.

The [previous 49-point run](run-49.json) preceded the change to partial updates. After an edit the SDK now preserves the last update time of an unchanged part of a note. The registered note, provider and conversation examples compare the stored text, source links and revision information.

The [47-point run](run-47.json) preceded the change to index updates. All 26 file and session update examples matched the release. The [upgrade record](heading-upgrade.json) follows the same SQLite database from an installed old December SDK through the upgrade, an ordinary refresh and a new process. The heading remained with its paragraph after the second open.

The [previous combined run](run-39.json) verified 39 conditions. This run adds exact-path search, promotion application, deep consolidation and light memory maintenance. Each accounts for two conditions.

[First combined measurement, 26/128](run-26.json). All 427 registered cases returned equal observations at SDK commit `bbf640c`. The summary links to the compressed original inputs and results and records their SHA-256. Subsequent measurements use their own files.

[Combined measurement, 35/128](run-35.json). The published package was installed from the checked-in lock using npm ci. Of 618 original cases, 617 matched and the transcript containing synthetic credentials differed. All 13 memory-budget histories and all 16 promotion ranking histories completed using the release-owned shared state database. [Earlier combined run, 30/128](run-30.json) retains three genuine state database opening failures. Their original nested causes were unavailable.

The release identity, source tag, Node, npm signatures and provenance are recorded in [release-auth.json](release-auth.json).

| Additional investigation | What was observed |
| --- | --- |
| [Simultaneous notes](concurrent-notes.tar.gz) | Two concurrent closures kept both notes with the correct origins. The release refused a write to a destination occupied after selection in the storage-component control. |
| [Protected reset and recovery](reset-and-recovery.tar.gz) | The December SDK search score correction made six of seven complete registered public histories agree. The original failure fixture on the old connection no longer reaches the release writer. |
| [Secret handling](redaction.json) | The release preserved synthetic secret text in a transcript and at the model boundary. The SDK masked it. |
| [Heartbeat](heartbeat.zip) | 24 of 39 store and migration outcomes agreed. The release and SDK also reported different Doctor findings. |

The additional investigations identify differences beyond the families in the combined score. The archives contain synthetic fixtures and their drivers. They can be inspected independently of the full GitHub Actions artifact.

[Embedding storage](embedding-cache.json) · [History repair](history-repair.json) · [Workspace templates](workspace-templates.json) · [Context overflow](context-overflow.json) · [Index identity](index-identity.json)

The following targeted comparisons were run with the December release and remain outside the combined score.

| Scenario | Observed behavior |
| --- | --- |
| [Scheduled jobs](scheduled-jobs.json) | The same four jobs read the same notes. December delivered them as session events. The SDK delivered four heartbeat notifications. The scheduling boundary was measured across seven timer advances. |
| [Memory flush configuration](flush-plan.zip) | The release configuration checker rejected nine of sixteen old profiles containing model or prompt overrides. Its CLI rejected both selected override examples and accepted the baseline. The SDK completed all three examples. |
| [Memory flush usage threshold](flush-trigger.json.gz) | With 176,000 tokens recorded under the original counter format, the release skipped the flush. The SDK attempted the flush and persisted one failed attempt. |

[Fresh and customized workspaces](bootstrap-fresh-and-custom.json) · [Flush with the December SDK profile](flush-trigger-sdk.json.gz) · [REM source and SDK](rem-source.json.gz) · [REM with the December SDK profile](rem-sdk.json.gz)

The [subsequent index identity check](index-identity-after-upgrade.json) compares all 79 source-level cases on the index-upgrade candidate. Of these, 76 agreed and three records with missing model information produced distinct error behavior. The published profile and model-input controls are in [the format report](index-format-models.json). The two scheduled deep-dreaming conditions, diary publication and durable session restoration have separate [scheduled](scheduled-deep.json), [diary](diary.json) and [session](durable-sessions.json) records.

Two [resumed model request examples](resumed-context.json) separately record the additional time and timezone message in the release, differing formatting of the tool result, and the replay of two user messages in a forked conversation.

Four [restart histories](restart-dec3-comparison.json) produced equal answers and equal note reads, with isolation preserved. In three histories OpenClaw returned a stale-index warning after reopening. The fourth history produced both warning states in two separate runs. The [original comparison](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/host_restart_session_evidence.py#L118) requires a warm search without a warning. Both conditions remain open.

With one unchanged note, disabling and re-enabling the temporary embedding cache over eight steps caused one provider request in OpenClaw and four in the SDK. [Summary](cache-disable-reopen.json) · [Per-step observations](cache-disable-reopen.json.gz)

The release removed the periodic heartbeat runner. Under the replacement scheduler it delivered two due jobs and kept the future job pending. Three frozen transcript histories matched independently. On the frozen normal flush step, the release skipped the write and the SDK saved a note. [Scheduler control](turn-runner.json) · [Transcript and flush](turn-filter-and-flush.json) · [First write](flush-first-write.json)

In the [stored index version example](index-identity-boundary.json), the release and SDK both repaired the same index and returned the requested note. The registered September criterion requires a refusal and an unchanged database. The current release also creates a different initial index version. [Raw observations](index-identity-boundary.raw.json.gz)

The September adapter now accepts the options object it received before versioned publication was added. Seventeen previously blocked publication cases passed on both releases. Two previously blocked search-result validations also passed with the original field layout. The SDK returned the same public results before and after the search repair. [Publication cases](september-publication-compatibility.json) · [Search receipts](september-search-compatibility.json)

The December release has separate settings for using archived conversations during background note-taking and for importing old conversations. The same frozen conversation was handled differently for the two purposes. An ordinary search agreed with the SDK. [Source decisions](session-source-purposes.json) · [Single search](session-search-example.json)

An independent [runtime guidance example](model-runtime-guidance.json) compared released prompt components with the first SDK model request. The release tells the model to skip a redundant memory search when the current turn already answers the question. It also includes current date and timezone context. This component check covers one input from the ten-profile family.

The scoped [SDK-side September replay](september-sdk-receipts.json) covered all 31 affected search cases. All 16 index-identity checks, eight query synchronization boundary checks and three of seven synchronization outcomes passed their original SDK validators. The four remaining outcomes (edit, deletion, rename, timestamp-only update) gave the same failure on the [pre-December checkout](september-sdk-before-december.json). This replay did not run the native September side and adds no December points.
