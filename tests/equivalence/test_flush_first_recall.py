"""Regression guards for the flush boundary gate, not evidence of native execution."""
from copy import deepcopy
import json

import pytest

from equivalence import flush_first_recall as recall
from equivalence.flush_execution import build_flush_execution_cases, run_flush_execution


def test_schedules_append_to_the_original_warm_input():
    original = build_flush_execution_cases()[-1]
    cases = recall.build_cases()
    assert original["id"] == recall.ORIGINAL and original["covers"] == []
    for case in cases:
        arguments = dict(case["input"])
        assert arguments.pop("firstRecallPublication") in recall.PHASES
        assert arguments == original["input"]
    recall.validate_registration(cases)
    for invalid in (cases[:-1], [*cases, cases[0]]):
        with pytest.raises(ValueError):
            recall.validate_registration(invalid)


def test_phase_replay_rejects_wrong_order_and_changed_physical_note(tmp_path):
    case = next(r for r in recall.build_cases() if r["input"]["firstRecallPublication"] == "during-first-query")
    public = run_flush_execution(case["input"], evidence_directory=tmp_path)
    raw, = json.loads((tmp_path / "python-raw.json").read_text())
    assert recall.validate_phase(case, public, raw, "python", evidence_directory=tmp_path)
    reordered = deepcopy(raw)
    events = reordered["firstRecallPublication"]["events"]
    release = next(e for e in events if e["mark"] == "release-publisher")
    events.remove(release)
    events.append(release)
    with pytest.raises(ValueError, match="outside the registered interval"):
        recall.validate_phase(case, public, reordered, "python", evidence_directory=tmp_path)
    (tmp_path / "first-recall-storage" / "workspace" / recall.TARGET).write_text("other")
    with pytest.raises(ValueError, match="Persisted"):
        recall.validate_phase(case, public, raw, "python", evidence_directory=tmp_path)


def test_boundary_requires_matching_free_reads_and_original_outcomes():
    # Build mock report rows to exercise gate admission; only the live harness
    # sets runtimeEvidenceValidated after reopening both engines' real captures.
    rows = []
    for case in [*build_flush_execution_cases(), *recall.build_cases()]:
        phase = case["input"].get("firstRecallPublication")
        public = run_flush_execution(case["input"])
        row = {**case, "openclaw": public, "python": deepcopy(public), "status": "matched",
               "referenceMode": "authenticated-official-release"}
        if phase:
            row.update(runtimeEvidenceValidated=True, flushFirstRecallEvidence={
                "id": case["id"], "phase": phase, "nativeSha256": "1" * 64, "sdkSha256": "2" * 64,
            })
        rows.append(row)
    assert recall.family_complete(rows)
    free = next(r for r in rows if r["id"] == recall.ORIGINAL)
    free["python"]["snapshots"][0]["firstRecall"].clear()
    assert not recall.family_complete(rows)
    free["python"] = deepcopy(free["openclaw"])
    failed = next(r for r in rows if r["id"] == "flush-execution-model-failure-exhaustion")
    for engine in ("openclaw", "python"):
        failed[engine]["snapshots"][0]["entry"].clear()
    assert not recall.family_complete(rows)
