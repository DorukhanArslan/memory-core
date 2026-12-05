"""Regression tests for the December comparison's input inventory and score."""

from copy import deepcopy
import json

import pytest

from equivalence.engine_unicode_collation import DIAGNOSTIC
from equivalence.targets.december_2026 import compare


@pytest.fixture(scope="module")
def scope():
    return json.loads((compare.ROOT / "equivalence/scope.json").read_bytes())


@pytest.fixture(scope="module")
def catalog():
    return json.loads((compare.HERE / "catalog.json").read_bytes())


@pytest.fixture(scope="module")
def cases(scope, catalog):
    return compare.checked_cases(scope, catalog)


def test_all_selected_inputs_come_from_reviewed_families(cases, catalog):
    grouped = {name: [c for c in cases if c["requirement"] == name] for name in compare.FAMILIES}
    assert len({case["id"] for case in cases}) == len(cases)
    for name, rows in grouped.items():
        assert len(rows) == catalog["families"][name]["cases"]
        assert compare.digest(compare.wire(rows)) == catalog["families"][name]["sha256"]


@pytest.mark.parametrize("bad_field", ["sha256", "unmeasured_family", "sourceCommit"])
def test_reject_changed_historical_catalog_even_for_partial_run(scope, catalog, bad_field):
    altered = deepcopy(catalog)
    if bad_field == "unmeasured_family":
        # Keeping the total constant is insufficient evidence for this family's inputs.
        family = next(
            (f for f in altered["families"] if f not in compare.FAMILIES), "forget.index-fence"
        )
        altered["families"][family]["sha256"] = "0" * 64
    else:
        altered[bad_field] = "0" * len(altered[bad_field])
    with pytest.raises(ValueError):
        compare.checked_cases(scope, altered)


def test_selected_family_cannot_lose_its_last_registered_input(scope, catalog, monkeypatch):
    originals = compare.build_cases()
    removed = next(c for c in reversed(originals) if c["requirement"] == "lexical.fts-query")
    monkeypatch.setattr(compare, "build_cases", lambda: [c for c in originals if c != removed])
    with pytest.raises(ValueError):
        compare.checked_cases(scope, catalog)


@pytest.mark.parametrize("status", ["matched", "mismatched", "blocked"])
def test_unicode_points_include_the_original_zero_credit_ordering_case(scope, cases, status):
    family = "engine.unicode-collation"
    family_cases = [c for c in cases if c["requirement"] == family]
    differential = next(c for c in family_cases if c["id"] == DIAGNOSTIC)
    assert differential["covers"] == []
    rows = [dict(c, status=status if c["id"] == DIAGNOSTIC else "matched") for c in family_cases]
    requirement = next(r for r in scope["requirements"] if r["id"] == family)
    points = compare.tally({"requirements": [requirement]}, rows)
    expected = "verified" if status == "matched" else status
    for point in requirement["acceptance"]:
        assert points[point["id"]]["status"] == expected
        assert points[point["id"]]["cases"] == 4


def test_public_results_preserve_type_and_unavailable_side(cases, tmp_path, monkeypatch):
    case = next(row for row in cases if row["operation"] == "bm25")
    monkeypatch.setattr(compare, "python_observation", lambda *_: ({"value": 1}, None))
    native = {"id": case["id"], "ok": True, "result": {"value": True}, "evidence": {}}
    error = {"name": "Error", "message": "Missing release owner"}
    for observation, status in (
        (native, "mismatched"),
        ({"id": case["id"], "ok": False, "error": error}, "blocked"),
    ):
        (row,) = compare.compare_results([case], {"rows": [observation]}, tmp_path)
        assert row["status"] == status
        assert row["sdk"]["result"] == {"value": 1}
        assert row["native"] == observation


def test_one_checked_case_cannot_stand_in_for_another(cases, tmp_path):
    originals = [c for c in cases if c["operation"] == "bm25"]
    assert len(originals) > 1
    native_ids = [{"id": c["id"]} for c in originals]
    native_ids[-1] = native_ids[0]
    with pytest.raises(ValueError):
        compare.compare_results(originals, {"rows": native_ids}, tmp_path)


def test_equal_outputs_without_tool_envelopes_stay_unverified(cases, tmp_path, monkeypatch):
    case = next(
        c
        for c in cases
        if c["operation"] == "get-contract-runtime" and c["covers"] and c["input"].get("steps")
    )
    observed = {"steps": [], "requests": []}
    monkeypatch.setattr(compare, "python_observation", lambda *_: (observed, []))
    native = {"id": case["id"], "ok": True, "result": observed, "evidence": {"diagnostic": None}}
    (row,) = compare.compare_results([case], {"rows": [native]}, tmp_path)
    assert row["status"] == "blocked"
    assert row["validationError"]
    assert row["native"]["result"] == row["sdk"]["result"]


def test_equal_transcript_text_cannot_hide_different_source_bytes(cases, tmp_path, monkeypatch):
    from equivalence.targets.december_2026.transcript_sources import observe_sdk
    from equivalence.transcript_boundary_acceptance import review_pair

    case = next(
        c for c in cases if c["id"] == "transcript-boundary-jsonl-physical-order-malformed-observer"
    )
    public, sdk_raw = observe_sdk(case, tmp_path)
    reference = [
        {
            "fixtureBase": str(tmp_path / "reference"),
            "reads": [{"result": observed} for observed in public["reads"]],
            "sourceCaptures": [{"bytes": case["input"]["initial"]["rawBytes"]}],
        }
    ]
    assert review_pair(case, public, public, reference, [sdk_raw])["publicMatch"]

    # Leave the full reader response and physical byte count alone. Exactly one
    # byte in the SDK evidence no longer agrees with the input actually read.
    sdk_raw["sourceCaptures"][0]["bytes"][0] ^= 1
    monkeypatch.setattr(compare, "python_observation", lambda *_: (public, sdk_raw))
    native = {"id": case["id"], "ok": True, "result": public, "evidence": {"diagnostic": reference}}
    (row,) = compare.compare_results([case], {"rows": [native]}, tmp_path)
    assert row["status"] == "blocked"
    assert "bytes" in row["validationError"].lower()


def test_unmeasured_family_receives_no_credit(scope, cases):
    rows = [dict(c, status="matched") for c in cases]
    scores = compare.tally(scope, rows)
    assert len(scores) == 128
    assert scores["forget.lineage-tombstones.outcomes"] == {"status": "verified", "cases": 3, "matched": 3}
    assert scores["forget.lineage-tombstones.boundaries"] == {"status": "verified", "cases": 1, "matched": 1}
    boundary = next(row for row in rows if row["id"] == "forget-boundaries-session-replay")
    boundary["status"] = "mismatched"
    assert compare.tally(scope, rows)["forget.lineage-tombstones.boundaries"]["status"] != "verified"
    for requirement in scope["requirements"]:
        if requirement["id"] in compare.FAMILIES:
            continue
        for point in requirement["acceptance"]:
            assert scores[point["id"]]["status"] == "unmeasured"
            assert scores[point["id"]]["cases"] == 0



@pytest.mark.parametrize("search_status,numeric_status", [("matched", "blocked"), ("blocked", "matched")])
def test_supplemental_controls_gate_only_their_own_family(scope, cases, search_status, numeric_status):
    from equivalence.targets.december_2026 import exact_path, promotion_reader

    rows = [dict(c, status="matched") for c in cases]
    scores = compare.tally(scope, rows, [
        {"id": exact_path.CONTROL_ID, "status": search_status},
        {"id": promotion_reader.CONTROL_ID, "status": numeric_status},
    ])
    for family, status in [(exact_path.REQUIREMENT, search_status), ("engine.numeric-boundaries", numeric_status)]:
        expected = "verified" if status == "matched" else "blocked"
        assert {v["status"] for k, v in scores.items() if k.startswith(family + ".")} == {expected}


def test_managed_heading_control_and_all_incremental_inputs_are_required(scope, cases):
    from equivalence.targets.december_2026 import incremental

    selected = {"requirements": [r for r in scope["requirements"] if r["id"] in incremental.HEADING_FAMILIES]}
    rows = [dict(c, status="matched") for c in cases]
    assert all(v["status"] == "blocked" for v in compare.tally(selected, rows).values())
    control = [{"id": incremental.CONTROL_ID, "status": "matched"}]
    assert all(v["status"] == "verified" for v in compare.tally(selected, rows, control).values())
    helper = next(r for r in rows if r["requirement"] == incremental.FAMILY and not r["covers"])
    helper["status"] = "mismatched"
    scores = compare.tally(selected, rows, control)
    assert scores["indexing.incremental-sync.outcomes"]["status"] == "mismatched"


def test_flush_usage_requires_all_registered_attempts_and_current_retry_control(scope, cases):
    from equivalence.targets.december_2026 import flush_usage

    rows = [dict(case, status="matched") for case in cases]
    cases_by_point = {"flush.trigger-usage.outcomes": 39, "flush.trigger-usage.boundaries": 32}
    before = compare.tally(scope, rows)
    control = dict(flush_usage.retry_control(), status="matched")
    after = compare.tally(scope, rows, [control])
    for point, count in cases_by_point.items():
        assert before[point]["status"] == "blocked"
        assert after[point] == {"status": "verified", "cases": count, "matched": count}

    rows = [row for row in rows if row["id"] != "flush-runtime-at-threshold"]
    with pytest.raises(ValueError, match="Missing registered flush"):
        compare.tally(scope, rows, [control])


def test_recovery_points_require_all_nine_pairs_and_their_physical_records(scope, cases):
    from equivalence import recovery_repair

    rows = [dict(case, status="matched", runtimeEvidenceValidated=True) for case in cases]
    points = compare.tally(scope, rows)
    for point in recovery_repair.POINTS:
        assert points[point] == {"status": "verified", "cases": 9, "matched": 9}

    repair = next(row for row in rows if row["operation"] == recovery_repair.INDEX)
    repair["runtimeEvidenceValidated"] = False
    points = compare.tally(scope, rows)
    assert all(points[point]["status"] == "blocked" for point in recovery_repair.POINTS)
    rows.remove(repair)
    with pytest.raises(ValueError, match="Missing original recovery"):
        compare.tally(scope, rows)
