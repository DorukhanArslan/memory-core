# OpenClaw v2026.12.3 memory comparison

**Final combined measurement for this batch: 39/128**, with 692 exact pairs, one transcript mismatch and zero blocked cases in 693 frozen inputs. The additional persisted ranking threshold control matched. [Türkçe 128 koşul](durum.md) · [Full summary](comparison.json) · [Clean wheel check](wheel.json)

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
