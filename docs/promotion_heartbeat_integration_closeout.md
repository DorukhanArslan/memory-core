# Promotion and heartbeat maintenance integration

This page preserves the September integration history. In the December release, heartbeat storage and migration outcomes agreed in 24 of the 39 original scenarios. The shared-profile repair also affected a different set of users. [December findings](openclaw-2026-12-3-equivalence.md) · [Acceptance tracker](parity-completion-checklist.md)

The 28 November comparison of `5d828c0` reached **125/128 conditions (+1)**. In the original first search after an automatic flush, OpenClaw and the SDK's standalone compatibility profile both returned the old note for an existing word and no result for a newly appended word. Both searches found the updated note after the keyword index refreshed. Four additional comparisons verified what happens when the refresh finishes before, during, between or after the two searches. All 124 earlier conditions passed. Of 1,674 cases, 1,671 matched and three differed (F08, F09 and F15), with zero blocked cases or engine errors. Three conditions still lack coverage, including heartbeat reconstruction and repair. The full gate returned exit code 1. [Full comparison](https://github.com/DorukhanArslan/memory-core/actions/runs/46170496898) · [Independent recount](https://github.com/DorukhanArslan/memory-core/blob/55431924b700793770516bb1dd50f7edf82f11e6/independent-review/first-recall/README.md)

## Earlier measurements and integration history

The 27 November comparison of `44b4eb2` reached **124/128 conditions (+1)**. In OpenClaw compatibility mode, both systems prepared a daily note that had two local filenames. They also prepared an ordinary single-name note. In both cases the model returned `NO_REPLY` and the bytes stayed intact. A directory occupying the target path stopped preparation before the model ran. The SDK keeps its stricter checks for writes. All 123 earlier conditions passed. Of 1,670 cases, 1,666 matched and four differed, with zero blocked cases or engine errors. Four conditions still lack coverage, including heartbeat reconstruction and repair. The full gate returned exit code 1. [Full comparison](https://github.com/DorukhanArslan/memory-core/actions/runs/46020719989) · [Independent recount](https://github.com/DorukhanArslan/memory-core/blob/c78885231cf01a498bfeaa0fc6c4d0508d070c15/independent-review/read-only-flush/README.md)

Earlier on 27 November, independent review verified **123/128 conditions (+1)** on product `4a65fc2`. Four interrupted-write cases matched in OpenClaw compatibility mode, completing `recovery.failure-publication`. A reopened chat preserved a user’s edit and could save a separate note to the requested date. All 122 earlier conditions passed again. Of 1,667 cases, 1,663 matched and four differed, with zero blocked cases or engine errors. The full gate returned exit code 1. Five conditions still lack coverage, including heartbeat reconstruction and repair. [Full comparison](https://github.com/DorukhanArslan/memory-core/actions/runs/45987128881) · [Independent recount](https://github.com/DorukhanArslan/memory-core/blob/95b108408409255cdf36c92ef627b50b0062440b/independent-review/interrupted-turn/README.md) · [PR #34](https://github.com/DorukhanArslan/memory-core/pull/34)

On 26 November, the full comparison of `bb40b5c` reached **122/128 (+3)**. Transcript archive reads, bootstrap file selection and promotion ranking each gained one boundary condition. All 39 heartbeat storage and migration cases still passed. The separate heartbeat reconstruction and repair boundary remains one of six open conditions. Four registered cases still differ, and the full gate returned exit code 1. [Full comparison](https://github.com/DorukhanArslan/memory-core/actions/runs/45840190038) · [Independent recount](https://github.com/DorukhanArslan/memory-core/blob/45ac3284219ac82bcec99353c5d5b896bdbae5d7/independent-review/remaining-memory-conditions/README.md)

The 23 November run of `fc4aad3` matched all 39 storage and migration examples across 69 paired process phases. All 8 query synchronization boundary examples passed on the same source, restoring the search retry condition and bringing the total to **119/128 (+1)**. Heartbeat repair guidance after reconstruction remains open. [Full comparison](https://github.com/DorukhanArslan/memory-core/actions/runs/45153594838) · [Independent recount](https://github.com/DorukhanArslan/memory-core/blob/9430a2cb23a6660f281adbeadb0fb1b926687fa4/independent-review/search-retry/README.md)

The 21 November measurement of candidate `f040ac1` verified `heartbeat.scratch.outcomes`. All 39 storage and migration cases matched, including archive recovery and reading the note after restart. A previous search retry condition reopened, leaving the net score at **118/128**. The separate heartbeat reconstruction and repair guidance condition remains open. [Full comparison](https://github.com/DorukhanArslan/memory-core/actions/runs/44927413199) · [Independent recount](https://github.com/DorukhanArslan/memory-core/blob/5bd9ac41dfa66b7732a6898b6a4e02366dd836de/independent-review/heartbeat-home/README.md)

The 18 November independent review verified **118/128 conditions (92.2%)**, with **10 remaining**. All 84 previously verified conditions passed, and 34 more passed. Of 1,623 cases, 1,615 matched, 8 differed and 0 were blocked. 8 conditions lack a comparison and 2 have unresolved comparisons. The first assessment stopped while resolving the reference path. A separate assessor read the same retained report and evidence from the single measurement. The archive assessor completed all behavior checks and stopped when the SDK's serialized output changed for the still-open ranking case F14. Independent review reproduced both SDK outputs. Two timestamps gained a decimal suffix while keeping the same value, and both candidate lists were empty. F14 received zero credit. Both hosted assessments remain blocked. The independent count uses the original measurement and replay receipts. The 64 contracts include 55 complete, 8 partial and 1 pending. That run measured `160c7c2`. [Full run](https://github.com/DorukhanArslan/memory-core/actions/runs/44214324963) · [Reviewed summary](https://github.com/DorukhanArslan/memory-core/actions/runs/44232754070/artifacts/14396301086) · [Independent acceptance decision](https://github.com/DorukhanArslan/memory-core/blob/34b52d79f6082e061b8f1ce47a6ca27d407fb391/independent-review/README.md) · [Active checklist](full-equivalence-checklist.md)

The preceding accepted comparison recorded this measurement: **84/128 verified conditions, 44 remaining**, with **39 complete,
six partial and 19 pending contracts**. The authenticated
[second full comparison](https://github.com/DorukhanArslan/memory-core/actions/runs/44137396647)
measures approved product source `907944e` through clean comparison head
`a27ec47`: **1,500 cases, 1,486 matches, 14 mismatches and zero blocked/errors**.
The [prompt runtime-context closeout](prompt_runtime_context_closeout.md)
verifies only the original `prompt.runtime-context.outcomes` and
`prompt.runtime-context.boundaries` conditions: **82 → 84/128, net +2**,
completing this contract at **2/2**. All 82 prior conditions, all 14 complete-family
gates and all ten prompt whole-pair raw replays are independently authenticated.
The old 14 SDK public mismatch hashes are unchanged; only the uncredited Native
warm-flush hash changed. That run left 14 differences open. The four older value
investigations were on hold. The full scope gate failed (actual exit 1,
`fullScopePassed: false`), with **42 uncovered and two registered unresolved
conditions**. Actual prompt composition and data labels match under the declared
sequential manual, non-incognito profile; model obedience and broader runtime
modes remain unclaimed. The first failed full run and its read-only capture
diagnosis retain their original zero-credit identities in the new closeout.

The preceding [reset-hook assessment](session_reset_boundaries_closeout.md)
records the historical measurement: **82/128 verified conditions, 46 remaining**,
with **38 complete, six partial and 20 pending contracts**. The single full run measures approved
product source `3d70e59` through comparison head `a1bdec4`: **1,490 cases,
1,476 matches, 14 mismatches and zero blocked/errors**. The
[reset-hook boundary closeout](session_reset_boundaries_closeout.md) verifies
one original condition through seven complete real-owner cases:
**81 → 82/128, net +1**. Saved source windows, whole trust records and complete
search/read results agree, including sequential filename collisions and real
write failure/recovery. All previously verified conditions are preserved.
The old 14 SDK mismatch payload hashes are unchanged; the Native warm-flush
hash changed again and still earns no credit. The separate reset outcomes and
broader lifecycle remain partial. The full scope gate still fails with
44 uncovered and two registered unresolved conditions.

The preceding [embedding-cache assessment](embedding_cache_lifecycle_closeout.md)
records the historical measurement: **81/128 verified conditions, 47 remaining**,
with **38 complete,
five partial and 21 pending contracts**. The single full run measures approved
product source `f8a8ffd` through comparison head `d53c91e`: **1,483 cases,
1,469 matches, 14 mismatches and zero blocked/errors**. The
[embedding-cache closeout](embedding_cache_lifecycle_closeout.md) records three
SDK changes and verifies both original cache conditions through eight complete
real-owner cases: **79 → 81/128, net +2**. Complete cache/BLOB state, identities
and actual embedding calls match; the outer publication difference is retained
and broader lifecycle remains partial. All previously verified conditions are
preserved. The old 14 SDK mismatch payloads are unchanged; one Native warm-flush
payload hash changed and still earns no credit.

The preceding [recall recording closeout](recall_signals_closeout.md) retains
its **79/128** assessment (49 remaining), measuring `c047294` through `970d5d6`:
**1,475 cases, 1,461 matches, 14 mismatches and zero blocked/errors**, with
37 complete, five partial and 22 pending contracts. Its six-case recall family
verified both conditions: **77 → 79/128, net +2**.

The historical [query-sync boundary closeout](query_sync_boundaries_closeout.md)
records **73/128 verified conditions, 55 remaining**, in its complete
local catalog on clean code head `d6bb805`: **1,452 cases, 1,438 matches, 14
mismatches and zero blocked/errors**. Independent audit verifies the original
query-sync boundary and restores the original natural-turn outcome point after
all four complete host cases match. The fixed scope remains 128 conditions.
That historical assessment had 34 complete, five partial and 25 pending contracts;
its full gate failed with 53 uncovered and two registered unresolved conditions.

The changed provider-none on-search SDK passes **11,166 whole-suite tests** with
zero failures and 1,974 uncredited skips. Both local wheel/sdist consumers pass;
code-head Python 3.11/3.12 package checks and consumers pass. The hosted Native
smoke catalog still has 1,434 matches and 18 mismatches, zero blocked/errors;
its new boundary packet matches 8/8 and its guard passes all 832 tests. Hosted
notice comparisons still differ in all four cases. Exact executions belong to clean code
head `d6bb805`; later documentation or merge commits must not relabel this evidence.
Implementation review is tracked in [PR #17](https://github.com/DorukhanArslan/memory-core/pull/17).
Source classification remains `partial`, and the bounded schedules do not cover
every provider or interleaving.

All fifteen previous SDK mismatch payloads stay unchanged. The cold Unicode
Native warning/corpora fields return in this full run; their earlier missing
notice timing remains unproved and no notice-policy fix is inferred. The warm
flush case retains changed Native first-recall arrays, remains mismatched and
receives no credit. The prior cold-retry and passive-notice packets keep their
zero-credit identities. This historical maintenance package still awards zero;
none of its original captures is relabeled.

This is the historical zero-credit maintenance closeout. Subsequent work is
recorded separately in the [promotion apply/reconciliation closeout](promotion_apply_reconcile_closeout.md):
its fresh integrated baseline verifies 64/128 conditions. That later evidence
does not rerun or relabel this maintenance package's original captures.

The later [host restart development packet](host_restart_recall_development_closeout.md)
adds three authenticated but mismatched process comparisons and awards zero
conditions. At that stage the verified baseline was 64/128, with 64 remaining;
this document's 62/128 figures below describe its historical maintenance baseline.
The [source-policy/factory follow-up](host_restart_policy_closeout.md) subsequently
fixes HostKit clock/acquisition wiring and retains the remaining restart
differences. It also awards zero conditions; historical captures stay unchanged.
The next [managed-index package](host_restart_managed_closeout.md) records three
matching restart scenarios and one remaining sessions mismatch. It keeps the
same 64/128 verified baseline and does not relabel this maintenance evidence.
The later [session publication owner package](session_publication_closeout.md)
adds scoped refresh, real committed notifications and query-generation custody.
It also awards zero conditions. Its later managed runner and complete process
comparison are now recorded in the new closeout linked above.

This package integrates already reviewed fixes for the existing promotion and
heartbeat contracts. It adds no acceptance condition and awards **zero new
acceptance points**. This package's historical full differential baseline remains **62/128
(48.4%)**, with **66 conditions remaining**: 28 complete, six partial and 30
pending contracts. This percentage measures verified conditions, not effort or
time. The fixed 64-contract scope SHA-256 is
`a8e066e63970dd0be734485d62a5932640894b8c0a42f47ac3eb67f784cbc7b9`.

## Behavior fixed

- Promotion rejects candidates with no live source before reading MEMORY.md,
  planning a model request, or acquiring a promotion write lock. Rejection
  receipts and the SDK's richer result remain available. A valid candidate
  still respects the actual competing lock and is promotable after release.
- Heartbeat scratch belongs to a durable monitor identity and generation.
  Prepared host turns and first Lab edits retain that owner; competing edits,
  deleted owners and replacement generations cannot overwrite newer state.
- Doctor preview validates source without mutating it. Repair explicitly
  prepares configured monitors, preserves legacy operator notes/unset state,
  supports an explicit store filename and guards writes and rollback with the
  held owner, generation and revision.
- A confirmed single-thread Linux zombie claim can be recovered. Live,
  orphaned and multiple claims remain protected; unreadable or denied process
  evidence remains conservatively live. Scheduler execution was not added.

## Retained original comparisons

The promotion comparison retains its genuine directory-read failure before
the fix and matches the same input after the fix. Both immutable reports and
the source/capability limits are recorded in
[the promotion plan](promotion_apply_reconcile_plan.md). This is one bounded
input with empty coverage, not completion of contract 43.

Doctor retains the same 22 inputs and 44 Native/SDK phase pairs before and
after the fix. Corrected report SHA-256 is
`ed1c8aa06b8925af79c5b766d84ee4bab392b76cccca529d9b19551974536ca7`;
its 776-artifact manifest is
`08b2f3a75300772a48d086bd159390a798a212ffd19331cc16e20ec723dbc367`.
Independent review verified all artifacts and phases. Preview and durable
owner outcomes are fixed, but all 22 whole comparisons still differ under the
unchanged comparison rules. Actual IDs, CLI hints, physical paths, file
statistics and errors remain visible. Agreement of selected final monitor
fields is descriptive only and receives no credit. See
[the Doctor fix](heartbeat_doctor_sdk_fix.md).

The last complete differential catalog ran on `21177bf` with SDK source hash
`38f3c9ce2fcca74060c81b01ad17f893d6a5cd5d186061eed1a2f9158929192d`:
1,395 cases, 1,381 matches, 14 differences, no blocked cases or runner errors.
This maintenance closeout does not rerun that complete catalog or attribute
its historical evidence to the changed SDK. The acceptance count is unchanged;
the full gate remains mismatched/incomplete.

## Integration checks

The fresh complete regression run at clean
`10a9fbddeed0ad8b9dba46bcccb7fdde555d4c40` passed **6,713 tests, zero
failures and 1,625 historical/live skips in 429.28 seconds**. Skips grant no
acceptance credit. The 156-file SDK source SHA-256 is
`d420a282498ae38fbabd5026795e49332ccc343515b89f3d050179fd82849ad0`.

The first integration run at `d3af932` is retained unchanged: 6,712 passed,
one stale fixture failed and 1,625 skipped in 442.79 seconds. That fixture
held a promotion lock with no candidate. The corrected test records a real
recall against a real daily source, checks that the held lock preserves
MEMORY/source/recall and its own bytes, then promotes the exact same candidate
after release. It keeps the original locked-result expectation and changes no
production code. The focused promotion selection passed 45 tests.

Both clean offline wheel and sdist installation consumers passed at `d3af932`
with the identical SDK source hash. They check installed imports, real FTS and
host lifecycle, save/immediate recall/reopen, continuation and replay, trust,
public types and ten rejected invalid typed calls. They are not source-tree
imports presented as installed-package evidence.

Lint-only follow-up `5a46af3d3e83906129af3178c7b3777fe875f3eb` removes an
unused probe import and splits compound test statements. Its 45 affected guard
and scratch-authority tests pass in 4.37 seconds; all 36 changed Python files
pass Ruff. No SDK bytes changed. Historical protected captures remain bound to
their original producers and are not relabeled as executions of this edited
probe. Source inventory validates all 64 contracts, 128 conditions and 196
upstream modules; inventory itself grants no behavioral credit. Diff checks pass.

Retained integration log hashes:

| Local artifact under `.equivalence-results/` | SHA-256 |
| --- | --- |
| `heartbeat-promotion-integrated-regressions.log` (first failure) | `a9df794cd15948bce79243933ddd0f591af4bdea5023c7aad7f9e18ab10ae92d` |
| `heartbeat-promotion-integrated-regressions-real-candidate.log` | `3c25d5ed8e8b5fc2370cc65fd5b465ac653db0ee6f280f0e4cb5f9bd32df6da5` |
| `heartbeat-promotion-integrated-distributions.log` | `5ab5b80c2988231235994c790d95f1a56baeb13b3e2431d30e65498e4cd73827` |
| `heartbeat-promotion-lint-followup.log` | `f74be41fe67fa9552ff38e6f3c829ff9e0bee58357450396cea352de1098c0f2` |

Logs remain in this integration worktree; large raw packets remain in their
original sealed local directories. They are not claimed to be uploaded by a
Git commit. All checks used blank provider credentials and no paid model calls.
Reference source-build reproduction remains false.


## Stop point

At the user's request, work stops after this integration closeout. Expanded
executable preparation for the eight additional promotion inputs and whole-host
restart proof remains in separate branches. The provisional promotion literal
proposal included in this package is not an executed or accepted comparison.
The expanded adapters are not merged and receive no acceptance credit. No next
task, new protected capture, provider request or environment publication is
started as part of this closeout.

The status of every contract is retained in
[the full checklist](full-equivalence-checklist.md). No additional user detail
is needed to review this package; further work awaits the user's next command.
