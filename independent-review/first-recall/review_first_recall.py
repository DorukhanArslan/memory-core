"""Independent recount of the pinned 128 conditions from the sealed GitHub comparison."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace
from zipfile import ZipFile

BASE = "c78885231cf01a498bfeaa0fc6c4d0508d070c15"
BASE_RUN = 46020719989
BASE_READER = "a14644c95212b4529ac8c0477fff55aeca1d3425590a2351962ccb73d8f3e074"
BASE_DECISION = "0083ddf9c10484aae9e071deccf098912dee1c2085a561ebc3429365a53b9b40"
N = 1670
F03 = "flush-execution-warm-index-first-recall"
POINT = "flush.execute-finalize.boundaries"
REQ = "flush.execute-finalize"
PHASES = ("after-first-pair", "during-first-query", "before-first-pair", "between-first-queries")
IDS = ["flush-first-recall-" + p for p in PHASES]
OLD, NEW = "obsoletekiwi\n", "obsoletekiwi\nfreshmangosteen"
TERMS = ("obsoletekiwi", "freshmangosteen")
PATH = "memory/2026-05-03.md"


def need(ok, message):
    if not ok:
        raise ValueError(message)


def show(root, name, digest):
    blob = subprocess.check_output(["git", "-C", root, "show", BASE + ":independent-review/read-only-flush/" + name])
    need(sha256(blob).hexdigest() == digest, "Changed immutable " + name)
    return blob


def predecessors(root, base):
    previous = ModuleType("independent124")
    exec(compile(show(root, "review_flush_boundary.py", BASE_READER), "review_flush_boundary.py", "exec"), previous.__dict__)
    # The last independent reviewer authenticates its own parent archive. Both
    # the archive and its GitHub envelope are also pinned in the accepted 124 commit.
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td) / "full-45987128881"
        for ext, d in ((".zip", "900423902b6e82ed897e4a79d5d8a15156e9816a801614581818b040c62851bb"),
                       ("-envelope.json", "6b1fa46ef2bac7d80b3918bfd9951cd04ad467f4548cf7a6ae25bb62c3b38e89")):
            name = folder.name + ext
            (folder.parent / name).write_bytes(show(root, name, d))
        with ZipFile(folder.with_suffix(".zip")) as z:
            z.extractall(folder)
        p, old, legacy, prior, _, _ = previous.load_previous(root, folder)
    decision = json.loads(show(root, f"independent-{BASE_RUN}.json", BASE_DECISION))
    src = prior.read(base / "assessment.json")
    need(prior.artifact(base, BASE_RUN, decision["measurement"], decision["archive"]["sha256"]) == decision["archive"]
         and src["report"] == decision["report"] and all(decision[k] == v for k, v in src["observedAssessment"].items())
         and decision["conditions"] == 128 and decision["verified"] == 124 and decision["registeredCases"] == N,
         "Original authenticated 124 decision and archive disagree")
    return previous, p, old, legacy, prior, decision, src


def definition_hash(prior, rows, defs):
    items = []
    for r, d in zip(rows, defs, strict=True):
        dropped = r.get("omittedDefinitionFields", [])
        need(set(dropped) <= ({"diagnosticOnly", "fixtureSource"} & d.keys())
             and dropped == sorted(set(dropped)) and r["id"] == d["id"], "Changed original case definition")
        items.append({k: v for k, v in d.items() if k not in dropped})
    return prior.digest(prior.canonical(items))


def expected_first(phase):
    texts = {"after-first-pair": (OLD, None), "during-first-query": (None, NEW),
             "before-first-pair": (NEW, NEW), "between-first-queries": (OLD, NEW)}[phase]
    return {key: {"available": True, "results": [] if text is None else
                  [{"path": PATH, "startLine": 1, "endLine": 2, "snippet": text}]}
            for key, text in zip(TERMS, texts, strict=True)}


def fixed_part(value):
    # Retain the complete first responses separately; all other public fields
    # are compared with the same frozen response observed in the 124 run.
    snap, = value["snapshots"]
    return {**value, "snapshots": [{k: v for k, v in snap.items() if k != "firstRecall"}]}


def characterize_witness(case, public, witness, side, baseline, equal):
    phase = case["input"]["firstRecallPublication"]
    need(witness["phase"] == phase and case["id"] == "flush-first-recall-" + phase, "Wrong captured schedule")
    events = witness["events"]
    def index(mark, **spec):
        matches = [i for i, e in enumerate(events) if e["mark"] == mark and all(e.get(k) == v for k, v in spec.items())]
        need(len(matches) == 1, f"Expected one {mark} event on {side}")
        return matches[0]
    def physical(index, text, file, expected_id=None):
        state = events[index]["state"]
        chunk, = state["chunks"]
        src, = state["sources"]
        need(chunk["path"] == src["path"] == PATH and isinstance(chunk["id"], str) and chunk["id"]
             and chunk["text"] == text and src["hash"] == sha256(text.encode()).hexdigest()
             and state["targetBytesBase64"] == base64.b64encode(file.encode()).decode()
             and (expected_id is None or expected_id == chunk["id"]), f"{side} SQLite/file witness differs at {index}")
        return chunk["id"]
    warm, flushed, explicit = (index(x) for x in ("warmed", "after-flush", "after-explicit-sync"))
    old_id = physical(warm, OLD, OLD)
    physical(flushed, OLD, NEW, old_id)
    new_id = physical(explicit, NEW, NEW)
    need(new_id != old_id, "Same chunk identity before and after replacement")
    sequence = [warm, flushed]
    q = {}
    snap, = public["snapshots"]
    for pair in ("first", "settled"):
        if pair == "settled":
            sequence.append(explicit)
        for term in TERMS:
            before, after = (index(m, pair=pair, query=term) for m in ("before-query", "after-query"))
            sequence.extend((before, after))
            q[pair, term] = (before, after)
            answer = snap["firstRecall" if pair == "first" else "afterSyncRecall"][term]
            need(equal(answer, events[after]["response"]), "Original search response differs from witness")
    need(sequence == sorted(sequence) and len(set(sequence)) == len(sequence), "Observation order differs")
    first = [i for term in TERMS for i in q["first", term]]
    cut = {"after-first-pair": 4, "between-first-queries": 2, "during-first-query": 1, "before-first-pair": 0}[phase]
    for i, pos in enumerate(first):
        physical(pos, OLD if i < cut else NEW, NEW, old_id if i < cut else new_id)
    for term in TERMS:
        for pos in q["settled", term]:
            physical(pos, NEW, NEW, new_id)
    lo, hi = ([flushed] + first)[cut], (first + [explicit])[cut]
    release = index("release-publisher")
    starts = [(i, e["reason"]) for i, e in enumerate(events) if e["mark"] == "publisher-enter"]
    ends = [(i, e["reason"]) for i, e in enumerate(events) if e["mark"] == "publisher-completed"]
    reasons = {"search", "watch", "fixture-publish-before-first-pair"} if side == "openclaw" else {"flush"}
    completed = [i for i, why in ends if why in reasons and release < i < hi
                 and any(why == start_why and start_i < i for start_i, start_why in starts)]
    need(lo < release < hi and completed, "Real publisher did not complete within the original interval")
    physical(completed[0], NEW, NEW, new_id)
    if phase == "during-first-query":
        selecting, enriched = index("before-enrichment"), index("after-enrichment")
        need(lo < selecting < release < completed[0] < enriched < hi and events[selecting]["candidateIds"] == [old_id]
             and events[enriched]["resultIds"] == [], "Missing live candidate invalidation")
        physical(selecting, OLD, NEW, old_id)
        physical(enriched, NEW, NEW, new_id)
    return {"matchesSchedule": equal(fixed_part(public), baseline) and equal(snap["firstRecall"], expected_first(phase)),
            "oldChunk": old_id, "newChunk": new_id, "publicationEvent": completed[0], "events": len(events),
            "firstRecall": snap["firstRecall"], "afterSyncRecall": snap["afterSyncRecall"]}


def first_receipts(rows, audit, prev_source, old, prior, equal):
    lookup = {r["id"]: r for r in rows if r["requirement"] == REQ}
    pairs = audit["flushExecutionPublicPairs"]
    need(set(pairs) == {cid for cid, r in lookup.items() if r["status"] != "blocked"} and len(lookup) == 19,
         "Changed original or phase-control public pair inventory")
    for cid, pair in pairs.items():
        row = lookup[cid]
        old.public_pair(cid, pair, row, prior, equal)
        row.update(pair)
        need(row["referenceMode"] == "authenticated-official-release", "Wrong release for " + cid)
    group = audit["appendedFamilyReplays"][POINT]
    need(group["gate"] == "flushFirstRecallBoundariesComplete" and group["scopePoints"] == [POINT]
         and [r["id"] for r in group["cases"]] == IDS, "Missing or reordered new physical receipts")
    base = fixed_part(prev_source["previousMismatchPublicPairs"][F03]["openclaw"])
    result = {}
    for replay in group["cases"]:
        cid = replay["id"]
        row = lookup[cid]
        need(row["flushFirstRecallEvidence"] == {"id": cid, "phase": replay["phase"], "nativeSha256": replay["nativeRawSha256"],
             "sdkSha256": replay["sdkRawSha256"]} and replay["validated"] is True and row["runtimeEvidenceValidated"] is True
             and replay["publicMatch"] is (row["status"] == "matched") and replay["phase"] == row["input"]["firstRecallPublication"]
             and min(replay[k] for k in ("nativeRawFileBytes", "sdkRawFileBytes", "protectedWorkerThreads", "fixtureSourceCaptures")) > 0
             and replay["traceFiles"] == replay["protectedWorkerThreads"] + 1
             and all(prior.valid_hash(replay[k]) for k in ("nativeRawSha256", "sdkRawSha256", "originalStdoutSha256", "originalStderrSha256")),
             "Disconnected or incomplete replay receipt " + cid)
        observations = {side: characterize_witness(row, row[side], replay[wk], side, base, equal)
                        for side, wk in (("openclaw", "nativeWitness"), ("python", "sdkWitness"))}
        result[cid] = {"status": row["status"], "receipt": {k:v for k,v in replay.items() if not k.endswith("Witness")},
                       "observations": observations, "wholePublicSha256": row["publicValueSha256"]}
    free = lookup[F03]
    outcomes = [r for r in lookup.values() if r["covers"] == [REQ + ".outcomes"]]
    digest = sha256(json.dumps([(r["id"],r.get("openclaw")) for r in outcomes], sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    baseline_values = "19cf767effcb8de6a9ba343c6405f877dc7c3b913815cfc39ae11464c7de26ef"
    confirmed = (digest == baseline_values and len(outcomes) == 14 and all(r["status"] == "matched" for r in outcomes)
                 and free["status"] == "matched" and equal(fixed_part(free["openclaw"]), base)
                 and any(equal(free["openclaw"]["snapshots"][0]["firstRecall"], expected_first(p)) for p in PHASES)
                 and all(r["status"] == "matched" and all(v["matchesSchedule"] for v in r["observations"].values()) for r in result.values()))
    return bool(confirmed), result, {"caseId":F03,"status":free["status"],"publicPair":pairs.get(F03),
                                     "wholePublicSha256":free.get("publicValueSha256"),"originalOutcomePairsSha256":digest}


def review(args):
    root, folder, base = (getattr(args, k).resolve() for k in ("measurement", "summary", "previous_summary"))
    if args.run == BASE_RUN:
        with tempfile.TemporaryDirectory() as temp:
            reader = Path(temp) / "review_flush_boundary.py"
            reader.write_bytes(show(root, reader.name, BASE_READER))
            result = subprocess.check_output([sys.executable, str(reader), *sys.argv[1:]])
            need(sha256(result).hexdigest() == BASE_DECISION, "The original 124 decision failed independent reproduction")
            return json.loads(result)
    sys.path[:0] = [str(root), str(root / ".github/scripts")]
    from equivalence.cases import build_cases
    from equivalence.catalog_migration import definition_authority
    from equivalence.harness import _same_json as equal
    import followup_seal as pin

    previous, p, old, legacy, prior, before, source = predecessors(root, base)
    archive = prior.artifact(folder, args.run, args.head, args.archive_sha256)
    audit, seal, after = [prior.read(folder / (k + ".json")) for k in ("assessment", "source-seal", "source-after")]
    prior.source(root, seal, after, args.head, pin)
    need(pin.PRODUCT == args.product and seal["scopeSha256"] == before["scopeSha256"] == prior.SCOPE, "Wrong product or immutable scope")
    proj = audit["projection"]
    need(audit["completeReportParsed"] is True and audit["originalEnginesExecuted"] is False
         and proj["kind"] == "pinned-differential-acceptance" and proj["reference"] == before["reference"]
         and proj["reference"]["commit"] == prior.REFERENCE and proj["paidProviderCalls"] == 0
         and proj["providerCredentialsForwarded"] is False, "Incomplete parsing or different runtime")
    for key,name in (("reference","reference.json"),("scope","scope.json"),("sourceMap","source-map.json")):
        need(proj["manifestSha256"][key] == prior.file_sha(root / "equivalence" / name), "Manifest " + key)
    need(proj["casesSha256"] == prior.file_sha(root / "equivalence/cases.py"), "Original registered cases source")
    end, term = old.original_process(folder, args.run, audit, proj, prior)
    defs = build_cases()
    catalog = prior.digest(prior.canonical(defs))
    need(len(defs) == seal["registeredCases"] == N + len(IDS) and catalog == seal["catalogSha256"] == pin.CATALOG_SHA
         and catalog == "785eafa7199e5b9c323f63c610b14f9c28694f5f4b1980a57bd7dbc578baa57b"
         and prior.digest(prior.canonical(defs[:N])) == before["catalogSha256"]
         and [d["id"] for d in defs[N:]] == IDS and definition_authority(defs,fif_version="v6") == seal["definitionMigration"],
         "Different registered catalog or migration")
    need(seal["previousCatalog"] == {"registeredCases":N,"sha256":before["catalogSha256"],"completePrefixUnchanged":True}
         and seal["definitionMigration"]["flushFirstRecallBoundaryAppend"] == [
             {"index":n,"id":d["id"],"definitionSha256":prior.digest(prior.canonical(d))} for n,d in enumerate(defs[N:],N)]
         and all(r["covers"] == [POINT] and r["requirement"] == REQ and r["operation"] == "flush-execution-runtime" for r in defs[N:]),
         "Invalid append authority")
    need(audit["previousComparison"] == pin.PREVIOUS_COMPARISON == {"decisionCommit": BASE, "runId": BASE_RUN,
         "verified": 124, "reportSha256": before["report"]["sha256"], "assessmentSha256": prior.file_sha(base / "assessment.json"),
         "registeredCases": N, "familyGates": before["families"]}, "Different accepted 124 baseline")
    compact = proj["cases"]
    need(definition_hash(prior, compact, defs) == proj["observedDefinitionsSha256"], "Whole definitions changed")
    prefix = {**proj, "cases":compact[:N], "observedDefinitionsSha256":definition_hash(prior,compact[:N],defs[:N])}
    rows, modes, interrupted = previous.rows_from_report(p, old, legacy, prior, root, defs[:N],
                                                         {**audit,"projection":prefix}, equal, False)
    for r,d in zip(compact[N:],defs[N:],strict=True):
        need(set(r) <= {"id","status","referenceMode","runtimeEvidenceValidated","publicValueSha256","flushFirstRecallEvidence"}
             and r["status"] in ("matched","mismatched","blocked"), "Wrong newly appended row")
        rows.append({**d, **r})

    physical_good, first_replays, free = first_receipts(rows, audit, source, old, prior, equal)
    gate, points, contracts, uncovered, unresolved = legacy.recount_current(
        prior, defs, rows, proj, prior.read(root / "equivalence/scope.json")["requirements"])
    need(set(gate) == set(before["families"]) | {POINT} and gate[POINT] is points[POINT] is physical_good,
         "First-recall condition, report, and observed schedules disagree")
    need(gate[p.OP] is points[p.POINT] is previous.interrupted_gate(p,gate,interrupted,rows),
         "Original interrupted write evidence or coverage")
    flush = previous.observed_boundaries(prior,rows,audit)
    controls = previous.inspect_legacy(prior,rows,defs,audit,False)
    flush_good = (controls["diagnostics"] == {"matched":92} and controls["automatic"] == {"matched":13} and gate[previous.OP]
                  and all(r["status"] == "matched" and all(r["verifiedBoundary"].values()) for r in flush.values()))
    need(len(flush) == 3 and points[previous.POINT] is gate[previous.POINT] is flush_good, "Old 124 read-only flush evidence")

    def checked(key, row, replay):
        if key == POINT:
            need({k:v for k,v in replay.items() if not k.endswith("Witness")} == first_replays[row["id"]]["receipt"], "New witness mismatch")
        elif key in (p.OP, previous.POINT):
            need(replay == (interrupted if key == p.OP else flush)[row["id"]]["receipt"], "Original family replay changed")
        else:
            prior.specialized_receipt(key, row, replay)
    extended = SimpleNamespace(**{**vars(prior), "specialized_receipt": checked})
    counts = old.full_replay(legacy,extended,folder,audit,rows,gate,pin.SDK_SHA)
    old_ids = old.replay_inventory(base,source,prior)
    new_ids = old.replay_inventory(folder,audit,prior)
    need(prior.file_sha(folder / "forget-family-replay.json") == audit["fifReplaySha256"]
         and {k:len(v) for k,v in old_ids.items()} == before["physicalReplayCounts"] and sum(before["physicalReplayCounts"].values()) == 230
         and {k:v for k,v in new_ids.items() if k != POINT} == old_ids and new_ids[POINT] == IDS
         and {k:len(v) for k,v in new_ids.items()} == counts, "Prior 230 ordered receipts or new replay IDs")
    appearances = Counter(r["status"] for r in rows)
    cases = {k:appearances[k] for k in ("matched","mismatched","blocked")}
    need(proj["summary"] == {**cases,"uncoveredAcceptance":len(uncovered)}, "Terminal case counts")
    for status,ids in (("mismatched","mismatchedCaseIds"),("blocked","blockedCaseIds")):
        need([r["id"] for r in rows if r["status"] == status] == term[ids], "Exceptional case IDs " + status)
    need(audit["mismatchMetadata"] == [{k:r[k] for k in ("id","operation","requirement","covers","publicValueSha256")}
         for r in rows if r["status"] == "mismatched"], "Whole differing values or scopes missing")
    status = "blocked" if cases["blocked"] or term["errors"] else "mismatched" if cases["mismatched"] else "incomplete" if uncovered or unresolved else "passed"
    need(term["status"] == status, "Terminal process status")
    metrics = {"verified":sum(points.values()),"remaining":len(uncovered)+len(unresolved),"uncovered":len(uncovered),
               "registeredUnresolved":len(unresolved),"contracts":contracts,"cases":cases,"families":gate,
               "points":[{"id":k,"verified":v} for k,v in points.items()]}
    need(audit["observedAssessment"] == metrics and audit.get("candidateAssessment") in (None,metrics),
         "Individual decisions disagree with the retained report")

    comparison = {**before,"previousMismatchWholeValues":{**before["previousMismatchWholeValues"],**before["resolvedHistoricalWholeValues"]}}
    changes, values, resolved, runtime = p.historical_pairs(audit,comparison,source,rows,old,prior,equal,False)
    old_points = {r["id"]:r["verified"] for r in before["points"]}
    need(list(points) == list(old_points) and len(points) == 128, "Frozen scope identity/order")
    gained = [k for k,v in points.items() if v and not old_points[k]]
    lost = [k for k,v in points.items() if old_points[k] and not v]
    delta = len(gained) - len(lost)
    need(metrics["verified"] == before["verified"] + delta, "Wrong transition")
    expected = {"decisionCommit":BASE,"decisionSha256":BASE_DECISION,"previousRun":BASE_RUN,"previousVerified":before["verified"],
                "verified":metrics["verified"],"delta":delta,"gained":gained,"lost":lost,
                "changedFamilyGates":{k:{"before":v,"after":gate[k]} for k,v in before["families"].items() if v != gate[k]},
                "newFamilyGates":{POINT:gate[POINT]},"physicalReplayCounts":counts,"originalRegisteredCases":N,
                "originalCaseStatusesNow":dict(Counter(r["status"] for r in rows[:N])),"originalCaseStatusChanges":changes,
                "previousMismatchWholeValues":{cid:{k:v[k] for k in ("status","before","after")} for cid,v in values.items()},
                "addedCases":[{"id":r["id"],"status":r["status"]} for r in rows[N:]]}
    need(audit["changeSince124"] == expected and audit["deltaFromPreviousHosted"] == delta, "Previous report delta")
    need(prior.artifact(folder,args.run,args.head,args.archive_sha256) == archive,"Archive changed during review")
    return {"kind":"independent-full-scope-recount","run":args.run,"measurement":args.head,"product":args.product,
            "reference":proj["reference"],"sdk":seal["productSdk"],"sdkTree":seal["sdkGitTree"],"scopeSha256":prior.SCOPE,
            "catalogSha256":catalog,"archive":archive,"report":audit["report"],"conditions":len(points),"registeredCases":len(rows),
            "unchangedPrefix":N,**metrics,"netChange":delta,"gained":gained,"lost":lost,"uncoveredIds":uncovered,"unresolvedIds":unresolved,
            "changedOriginalCaseStatuses":changes,"previousMismatchWholeValues":values,"resolvedHistoricalWholeValues":resolved,
            "appendedCases":[{"id":r["id"],"status":r["status"],"covers":r["covers"]} for r in rows[N:]],
            "firstRecallFree":free,"firstRecallObservations":first_replays,"flushPrerequisites":controls,
            "mismatchedCaseIds":term["mismatchedCaseIds"],"blockedCaseIds":term["blockedCaseIds"],"fullScopePassed":term["fullScopePassed"],
            "terminalStatus":status,"engineErrors":term["errors"],"actualReturnCode":end["actualReturnCode"],"elapsedSeconds":end["elapsedSeconds"],
            "physicalReplayCounts":counts,"originalRecoveryModes":modes,"historicalRuntimeChecks":runtime,
            "assessmentStatus":audit["status"],"assessmentErrors":audit["errors"],"baselineDecision":BASE,
            "reviewerSha256":prior.file_sha(Path(__file__))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("measurement","summary","previous-summary"):
        parser.add_argument("--" + key, type=Path, required=True)
    for key in ("head","product","archive-sha256"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--run", type=int, required=True)
    print(json.dumps(review(parser.parse_args()), indent=2, allow_nan=False))
