"""Warm flush reads observed before, during and after real index publication."""
from __future__ import annotations

import base64
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import re
import sqlite3

from equivalence.flush_execution import TARGET, build_flush_execution_cases
from equivalence.flush_plan_target import canonical

POINT = "flush.execute-finalize.boundaries"
REQUIREMENT = "flush.execute-finalize"
ORIGINAL = "flush-execution-warm-index-first-recall"
PHASES = ("after-first-pair", "during-first-query", "before-first-pair", "between-first-queries")
PREFIX = "flush-first-recall-"
LEGACY_SHA256 = "28339d372a57ca28d5ff21c1f0b4345bf236375ec3dd6689b01212083fa7d44f"
# Full public values of the fourteen non-warm cases from SDK 0436f5a.
# Their original native and SDK responses all matched in run 46020719989.
LEGACY_OUTCOMES_SHA256 = "19cf767effcb8de6a9ba343c6405f877dc7c3b913815cfc39ae11464c7de26ef"
# Both original hosts in run 46020719989 returned exactly these complete fields
# outside firstRecall, including file bytes, tool receipts, provenance and stamp.
SETTLED_SHA256 = "81e614c19134cc96043f78c1820fbcad0139d099393895662f6111f0b9a7e88a"
QUERIES = ("obsoletekiwi", "freshmangosteen")
OLD = QUERIES[0] + "\n"
NEW = OLD + QUERIES[1]


def build_cases():
    originals = build_flush_execution_cases()
    if sha256(canonical(originals)).hexdigest() != LEGACY_SHA256:
        raise ValueError("The fifteen original flush execution definitions changed")
    original = next(row for row in originals if row["id"] == ORIGINAL)
    cases = []
    for phase in PHASES:
        case = deepcopy(original)
        case.pop("declaredDeviation")
        case["id"] = PREFIX + phase
        case["input"]["firstRecallPublication"] = phase
        case["covers"] = [POINT]
        case["driverScope"] += ". Schedule real publication against the original first searches."
        case["normalizationPolicy"] += " Retain query responses and indexed source and chunk rows at the observed publication boundaries."
        cases.append(case)
    return cases


def _definition(row, case):
    return {k: row[k] for k in case}


def validate_registration(rows):
    phases = [row for row in rows if row["id"].startswith(PREFIX) or POINT in row["covers"]]
    if phases:
        cases = build_cases()
        if len(cases) != len(phases) or any(canonical(_definition(row, case)) != canonical(case)
                                            for row, case in zip(phases, cases)):
            raise ValueError("First-recall coverage requires every original phase in order")


def _recall(text):
    hits = [] if text is None else [{"path": TARGET, "startLine": 1, "endLine": 2, "snippet": text}]
    return {"available": True, "results": hits}


def _phase_values(phase):
    first, second = {
        "after-first-pair": (OLD, None),
        "during-first-query": (None, NEW),
        "before-first-pair": (NEW, NEW),
        "between-first-queries": (OLD, NEW),
    }[phase]
    return {QUERIES[0]: _recall(first), QUERIES[1]: _recall(second)}


def _check_public(public, phase=None):
    if len(public["snapshots"]) != 1:
        raise ValueError("Expected the original single-step warm flush")
    fixed = deepcopy(public)
    first = fixed["snapshots"][0].pop("firstRecall")
    if sha256(canonical(fixed)).hexdigest() != SETTLED_SHA256:
        raise ValueError("Flush file, receipt, provenance, stamp or post-sync recall changed")
    if phase and canonical(first) != canonical(_phase_values(phase)):
        raise ValueError("First search responses do not show the scheduled publication")
    if not phase and all(canonical(first) != canonical(_phase_values(p)) for p in PHASES):
        raise ValueError("The free-running first queries fall outside the observed publication orders")


def _state(event, index_text, disk_text):
    state = event["state"]
    chunks, sources = state["chunks"], state["sources"]
    if (len(chunks) != 1 or not isinstance(chunks[0]["id"], str) or not chunks[0]["id"]
            or chunks[0]["path"] != TARGET or chunks[0]["text"] != index_text
            or len(sources) != 1 or sources[0]["path"] != TARGET
            or sources[0]["hash"] != sha256(index_text.encode()).hexdigest()
            or state["targetBytesBase64"] != base64.b64encode(disk_text.encode()).decode("ascii")):
        raise ValueError(f"Unexpected SQLite or file contents at {event['mark']}")
    return chunks[0]["id"]


def _reopen_final(directory, side, recorded_state):
    root = Path(directory).resolve(strict=True)
    workspace = root / "first-recall-storage" / "workspace"
    target, index = workspace / TARGET, workspace / ".memory-core" / "main.sqlite"
    for path in (target, index):
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("A retained flush file is outside its captured workspace")
    # These table names are fixed by the two original stores. The retained WAL,
    # when present, is part of the database state observed by a read-only reader.
    chunks, sources = (("memory_index_chunks", "memory_index_sources") if side == "native" else
                       ("chunks", "memory_core_index_sources"))
    with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        actual_chunks = [dict(r) for r in db.execute(
            f"SELECT id,path,text FROM {chunks} WHERE path=? AND source='memory' ORDER BY id", (TARGET,))]
        actual_sources = [dict(r) for r in db.execute(
            f"SELECT path,hash FROM {sources} WHERE path=? AND source='memory'", (TARGET,))]
    actual = {"chunks": actual_chunks, "sources": actual_sources,
              "targetBytesBase64": base64.b64encode(target.read_bytes()).decode("ascii")}
    if canonical({k: recorded_state[k] for k in actual}) != canonical(actual):
        raise ValueError("Persisted SQLite rows or note bytes differ from the final observed read")


def validate_phase(case, public, raw_snapshot, side, *, evidence_directory=None):
    """Replay both public queries and their observed order against physical source/chunk rows."""
    phase = case["input"]["firstRecallPublication"]
    if case["id"] != PREFIX + phase or phase not in PHASES or side not in ("native", "python", "sdk"):
        raise ValueError("Unknown flush publication observation")
    _check_public(public, phase)
    snap = public["snapshots"][0]
    for key in ("bytesBase64", "toolResults", "provenance", "firstRecall", "afterSyncRecall", "sourceUnchanged"):
        if canonical(raw_snapshot[key]) != canonical(snap[key]):
            raise ValueError(f"Original {side} flush recording differs at {key}")
    recording = raw_snapshot["firstRecallPublication"]
    if recording["phase"] != phase:
        raise ValueError("Unexpected publication phase")
    events = recording["events"]

    def position(mark, **fields):
        hits = [i for i, e in enumerate(events) if e["mark"] == mark and all(e.get(k) == v for k, v in fields.items())]
        if len(hits) != 1:
            raise ValueError(f"Expected one {side} event for {mark} {fields}")
        return hits[0]

    warm, flushed = position("warmed"), position("after-flush")
    settled = position("after-explicit-sync")
    old_id = _state(events[warm], OLD, OLD)
    if _state(events[flushed], OLD, NEW) != old_id:
        raise ValueError("The old indexed chunk did not survive until the flush completed")
    new_id = _state(events[settled], NEW, NEW)
    if old_id == new_id:
        raise ValueError("Publishing the updated note did not replace its chunk identity")
    lookups = {}
    chronology = [warm, flushed]
    for pair in ("first", "settled"):
        if pair == "settled":
            chronology.append(settled)
        for query in QUERIES:
            before, after = (position(m, pair=pair, query=query) for m in ("before-query", "after-query"))
            chronology.extend((before, after))
            lookups[pair, query] = (before, after)
            observed = snap["firstRecall" if pair == "first" else "afterSyncRecall"][query]
            if canonical(events[after]["response"]) != canonical(observed):
                raise ValueError("Raw query receipt differs from its complete public response")
    if chronology != sorted(chronology):
        raise ValueError("The original warm, first and explicitly synchronized reads were reordered")

    b1, a1 = lookups["first", QUERIES[0]]
    b2, a2 = lookups["first", QUERIES[1]]
    first_states = {
        "before-first-pair": (NEW, NEW, NEW, NEW),
        "during-first-query": (OLD, NEW, NEW, NEW),
        "between-first-queries": (OLD, OLD, NEW, NEW),
        "after-first-pair": (OLD, OLD, OLD, OLD),
    }[phase]
    for i, expected in zip((b1, a1, b2, a2), first_states, strict=True):
        if _state(events[i], expected, NEW) != (new_id if expected == NEW else old_id):
            raise ValueError("First query observed a different physical chunk identity")
    for query in QUERIES:
        for i in lookups["settled", query]:
            if _state(events[i], NEW, NEW) != new_id:
                raise ValueError("A settled read observed a different physical chunk")

    if evidence_directory is not None:
        _reopen_final(evidence_directory, side, events[chronology[-1]]["state"])
    lo, hi = {"before-first-pair": (flushed, b1), "during-first-query": (b1, a1),
              "between-first-queries": (a1, b2), "after-first-pair": (a2, settled)}[phase]
    release = position("release-publisher")
    if not lo < release < hi:
        raise ValueError("The publisher was released outside the registered interval")
    # A native watcher may admit another sync. Require a real invocation that
    # finished after release and before the next observation, with its own reason.
    starts = [(i, e.get("reason")) for i, e in enumerate(events) if e["mark"] == "publisher-enter"]
    ends = [(i, e.get("reason")) for i, e in enumerate(events) if e["mark"] == "publisher-completed"]
    reasons = {"search", "watch", "fixture-publish-before-first-pair"} if side == "native" else {"flush"}
    if not any(start < end and release < end < hi and why in reasons and why == done
               and _state(events[end], NEW, NEW) == new_id for start, why in starts for end, done in ends):
        raise ValueError("Missing completed real publisher in the scheduled interval")
    if phase == "during-first-query":
        pre, post = position("before-enrichment"), position("after-enrichment")
        if (not b1 < pre < release < post < a1 or _state(events[pre], OLD, NEW) != old_id
                or _state(events[post], NEW, NEW) != new_id or events[pre]["candidateIds"] != [old_id]
                or events[post]["resultIds"] != []):
            raise ValueError("The selected old chunk must disappear during real enrichment")
    return True


def family_complete(rows):
    """Award the boundary only for matched originals and physically replayed controlled reads."""
    try:
        validate_registration(rows)
        selected = [r for r in rows if r["requirement"] == REQUIREMENT or POINT in r["covers"]]
        cases = [*build_flush_execution_cases(), *build_cases()]
        if len(selected) != len(cases):
            return False
        if sha256(canonical([(r["id"], r["openclaw"]) for r in selected
                             if r["covers"] == [REQUIREMENT + ".outcomes"]])).hexdigest() != LEGACY_OUTCOMES_SHA256:
            return False
        for row, case in zip(selected, cases, strict=True):
            if (canonical(_definition(row, case)) != canonical(case) or row["status"] != "matched"
                    or row["referenceMode"] != "authenticated-official-release"
                    or canonical(row["openclaw"]) != canonical(row["python"])):
                return False
            public = row["openclaw"]
            if ([s["label"] for s in public["snapshots"]] != [s["label"] for s in case["input"]["steps"]]
                    or public["provider"] != "none"):
                return False
            if case["id"] == ORIGINAL:
                _check_public(public)
            if POINT in case["covers"]:
                phase = case["input"]["firstRecallPublication"]
                _check_public(public, phase)
                receipt = row["flushFirstRecallEvidence"]
                if (row["runtimeEvidenceValidated"] is not True or receipt["id"] != case["id"]
                        or receipt["phase"] != phase or any(not re.fullmatch(r"[0-9a-f]{64}", receipt[key])
                                                          for key in ("nativeSha256", "sdkSha256"))):
                    return False
        return True
    except (KeyError, IndexError, TypeError, ValueError):
        return False
