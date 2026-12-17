import json
import sys

import pytest

from equivalence.targets.current import compare
from memory_remains.index.identity import MEMORY_CHUNKING_VERSION
from scripts import check_equivalence


def test_cli_runs_the_pinned_reference(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(compare, "run", lambda *args, **kwargs: called.append((args, kwargs)) or 1)
    monkeypatch.setattr(sys, "argv", ["check_equivalence", "--reference", str(tmp_path), "--node", "node",
                                     "--release-archive", "openclaw.tgz", "--report", "result.json"])
    assert check_equivalence.main() == 1
    assert called[0][0][0] == tmp_path and called[0][1] == {"smoke": False}
    assert MEMORY_CHUNKING_VERSION == 7


@pytest.mark.parametrize(("smoke", "different", "code"), [(False, False, 1), (True, True, 1), (True, False, 0)])
def test_bounded_comparisons_retain_differences_and_do_not_score_full_parity(tmp_path, monkeypatch,
                                                                            smoke, different, code):
    identity = {"tree": compare.PIN["tree"], "nodeVersion": "v" + compare.PIN["releaseNode"]}
    monkeypatch.setattr(compare, "_validate_reference", lambda *args: identity)
    monkeypatch.setattr(compare, "_command", lambda *args, **kwargs: compare.PIN["tagObject"])
    monkeypatch.setattr(compare, "verify_package", lambda *args: None)
    monkeypatch.setattr(compare, "check_sdk", lambda: {"commit": "sdk"})
    monkeypatch.setattr(compare, "run_release_suites", lambda *_: {"passed": False, "open": ["fixture"]})

    def observe(*args, native):
        rows = {name: ["child result"] if not different or native else [] for name in compare.OBSERVATIONS}
        masked = {"rawValuePresent": False, "content": [[{"type": "text", "text":
                  json.loads(compare.REDACTION_FIXTURE.read_bytes())["expectedText"]}]]}
        sample = compare.redaction_sample(raw=True) if native else dict.fromkeys(("live", "history", "replay"), masked)
        rows.update(dict.fromkeys(compare.REDACTION_ROUTES, sample))
        return rows, {}

    monkeypatch.setattr(compare, "observe", observe)
    report = tmp_path / "out.json"
    assert compare.run(tmp_path, tmp_path, tmp_path, tmp_path, report, smoke=smoke) == code
    result = json.loads(report.read_text())
    assert result["fullScopePassed"] is False
    if not smoke and not different:
        monkeypatch.setattr(compare, "run_release_suites", lambda *_: {"passed": True, "open": []})
        assert compare.run(tmp_path, tmp_path, tmp_path, tmp_path, report, smoke=False) == 0
        assert json.loads(report.read_bytes())["fullScopePassed"] is True
    assert all(result["observations"][name]["status"] == "expectedDeviation" for name in compare.REDACTION_ROUTES)
    sample = result["observations"]["restartAdmission"]
    assert sample["openclaw"] == ["child result"]
    assert sample["status"] == ("mismatched" if different else "matched")


def test_missing_reference_replaces_stale_report(tmp_path, monkeypatch):
    report = tmp_path / "result.json"
    report.write_text('{"fullScopePassed":true}')
    monkeypatch.setattr(sys, "argv", ["check_equivalence", "--reference", str(tmp_path), "--node", "node",
                                     "--release-archive", "openclaw.tgz", "--report", str(report)])
    assert check_equivalence.main() == 2
    result = json.loads(report.read_text())
    assert result["status"] == "blocked" and result["fullScopePassed"] is False
    assert result["target"] == compare.PIN["tag"]


def test_compaction_report_distinguishes_a_pending_call_a_filtered_call_and_a_rejection(tmp_path, monkeypatch):
    fixture = json.loads(compare.TOOL_FIXTURE.read_bytes())
    case = fixture["cases"]["compactionRefusedPending"]
    messages = [fixture["records"][key] for key in case["history"]]
    day, room = fixture["records"]["calls"]["content"]
    only_day = [messages[0], {**messages[1], "content": [day]}, messages[2]]
    complete = {"outcome": "compacted", "messages": [*messages, fixture["records"]["roomResult"]]}
    samples = {
        "compactionAllowedCompleted": complete,
        "compactionAllowedPending": {"outcome": "rejected", "messages": None, "reason": "invalid_replay_transcript"},
        "compactionRefusedCompleted": complete,
        "compactionRefusedPending": {"outcome": "compacted", "messages": only_day},
    }
    for name, sample in samples.items():
        (tmp_path / (name + ".json")).write_text(json.dumps({**sample, "executions": []}))
    monkeypatch.setattr(compare, "_run_probe", lambda *args: None)
    rows, _ = compare.observe_tools(tmp_path, tmp_path, tmp_path, {}, native=False)
    (tmp_path / "compactionRefusedPending.json").write_text(json.dumps({
        "outcome": "compacted", "messages": messages, "executions": [],
    }))
    with_pending, _ = compare.observe_tools(tmp_path, tmp_path, tmp_path, {}, native=False)
    day_result = rows["compactionRefusedCompleted"]["toolHistory"][2]
    assert with_pending["compactionRefusedPending"]["toolHistory"] == [day, room, day_result]
    assert rows["compactionRefusedPending"]["toolHistory"] == [day, day_result]
    assert rows["compactionRefusedCompleted"]["toolHistory"][-1]["toolCallId"] == room["id"]
    assert rows["compactionAllowedPending"] == {
        "outcome": "rejected", "reason": "invalid_replay_transcript", "toolHistory": None, "executions": [],
    }


def test_memory_fixture_exercises_indexed_forget_repair_and_promotion(tmp_path):
    fixture = json.loads(compare.MEMORY_FIXTURE.read_bytes())
    rows = compare.observe_memory(tmp_path, tmp_path, None, {"HOME": str(tmp_path), "TZ": "UTC"}, native=False)
    assert set(rows["fileDiscovery"]) == set(fixture["files"]) - {"memory/ignored.txt"}
    assert len(rows["keywordSearch"]) == len(rows["citations"]) == 2
    assert rows["keywordSearch"][0]["score"] > rows["keywordSearch"][1]["score"] > 0
    for hit, presentation in zip(rows["keywordSearch"], rows["citations"], strict=True):
        assert presentation["citation"] == f'{hit["path"]}#L{hit["startLine"]}-L{hit["endLine"]}'
    preview, applied = rows["forgetWorkspace"]
    assert preview["content"] == fixture["files"][fixture["forget"]["path"]]
    assert applied["content"] == "# Keep\nPublic entry.\n"
    assert applied["report"]["artifacts"]["indexChunks"] == applied["report"]["artifacts"]["ftsRows"] == 1
    initial, repeat = rows["repair"]
    assert initial["removedDanglingEntries"] == 1 and repeat["changed"] is False
    assert len(rows["promotionRanking"]) == rows["promotionWrite"]["appended"] == 1
    assert rows["promotionWrite"]["applied"] == [rows["promotionRanking"][0]["key"]]


def test_index_refresh_cannot_restore_a_forgotten_note(tmp_path):
    rows = compare.observe_forget_refresh(tmp_path, tmp_path, None, {"HOME": str(tmp_path), "TZ": "UTC"},
                                         native=False)
    retained = {"target": [], "control": ["memory/calendar.md"]}
    assert rows == {
        "forgetBeforeRefresh": {"target": ["memory/reminder.md"], "control": ["memory/calendar.md"]},
        "forgetDuringRefresh": retained,
        "forgetAfterRefresh": {**retained, "refresh": "revisionConflict"},
        "forgetAfterReopen": retained,
        "forgetAfterRetry": retained,
    }


def test_provider_results_masked_in_live_requests_storage_and_replay(tmp_path):
    rows = compare.observe_provider_redaction(tmp_path, tmp_path, None, {"HOME": str(tmp_path), "TZ": "UTC"}, native=False)
    assert set(rows) == {"redactionOpenAI", "redactionOpenRouter", "redactionAnthropic", "redactionGoogle"}
    assert compare.provider_results_masked(rows)
    rows["redactionAnthropic"]["live"]["rawValuePresent"] = True
    assert not compare.provider_results_masked(rows)


@pytest.mark.parametrize("boundary", ["live", "history", "replay"])
def test_expected_redaction_difference_requires_both_exact_outputs(boundary):
    raw = compare.redaction_sample(raw=True)
    masked = compare.redaction_sample(raw=False)
    assert compare.observation_status("unlistedRoute", raw, masked) == "mismatched"
    assert compare.observation_status("redactionOpenAI", {**raw, boundary: masked[boundary]}, masked) == "mismatched"
    assert compare.observation_status("redactionOpenAI", raw, {**masked, boundary: raw[boundary]}) == "mismatched"
    assert compare.observation_status("redactionOpenAI", masked, masked) == "matched"
    assert not compare.provider_results_masked(dict.fromkeys(compare.REDACTION_ROUTES, raw))


def test_session_index_reads_committed_search_rows_through_batch_and_restart(tmp_path):
    rows = compare.observe_session_index(tmp_path, tmp_path, None, {"HOME": str(tmp_path), "TZ": "UTC"}, native=False)
    empty = dict.fromkeys(("cobalt", "saffron", "juniper", "amber"), [])
    iris = ["sessions/main/iris.jsonl"]
    published = {**empty, "cobalt": iris, "saffron": ["sessions/main/maple.jsonl"], "juniper": iris}
    assert rows["sessionIndexPublicationTiming"] == [
        {"atMs": at, "hits": empty} for at in (3000, 4999, 5000, 32999)]
    assert rows["sessionIndexAfterQuietPeriod"] == rows["sessionIndexWhileClosed"] == published
    assert rows["sessionIndexAfterReopen"] == {**published, "amber": iris}
    assert rows["sessionIndexBeforeRestartQuietPeriod"] == []
    assert rows["sessionIndexActiveTurn"] == [[], [], iris]
    assert rows["sessionIndexContinuousWrites"] == [[], ["sessions/main/maple.jsonl"]]
    assert rows["sessionIndexMissedNotification"] == [[], iris]


def test_vector_and_hybrid_retrieval_rank_cite_and_reopen(tmp_path):
    rows = compare.observe_retrieval(tmp_path, None, None, {"HOME": str(tmp_path), "TZ": "UTC"}, native=False)
    cycling, tools = "memory/cycling.md", "memory/tools.md"
    for mode in ("vector", "hybrid"):
        first, second = rows[mode + "Semantic"]
        assert [first["path"], second["path"]] == [cycling, tools]
        assert first["score"] > second["score"] > 0
        assert first["citation"] == cycling + "#L1-L2"
        assert first["snippet"].endswith("\n\nSource: " + first["citation"])
        tied = rows[mode + "Tie"]
        second_tie = "greenhouse" if mode == "vector" else "seedlings"
        assert [hit["path"] for hit in tied] == ["memory/bulbs.md", f"memory/{second_tie}.md"]
        assert tied[0]["score"] == tied[1]["score"] > 0
        assert len(rows[mode + "Oblique"]) == 2
        assert rows[mode + "Empty"] == []
        assert rows[mode + "Reopen"] == {
            name: rows[mode + name] for name in ("Semantic", "Mixed", "Tie", "Dated", "Threshold", "Oblique", "Empty")
        }
    assert rows["vectorSemantic"][1]["score"] == 0.7999999970197678
    assert [hit["path"] for hit in rows["vectorThreshold"]] == [cycling]
    assert rows["hybridThreshold"] == []
    assert [hit["path"] for hit in rows["vectorMixed"]] == [cycling, tools]
    assert [hit["path"] for hit in rows["hybridMixed"]] == [tools, cycling]
    for mode, score in [("vector", 0.5), ("hybrid", 0.35)]:
        hit, = rows[mode + "Dated"]
        assert hit["path"] == "memory/2026-01-01.md"
        assert hit["score"] == score  # Admitted before decay at a minimum relevance of 0.65.


def test_release_coverage_requires_each_registered_case_to_pass(tmp_path):
    from equivalence.targets.current.coverage import summarize

    report = tmp_path / "junit.xml"
    report.write_text('<testsuites><testsuite><testcase classname="tests.integration.test_sample" name="one"/>'
                      '<testcase classname="tests.integration.test_sample" name="two"><skipped/></testcase>'
                      '</testsuite></testsuites>')
    result = summarize(report, {"group": ("sample", "absent")}, ["absent"])["group"]
    assert not result["passed"] and result["missing"] == ["absent"]
    assert [case["status"] for case in result["suites"]["sample"]] == ["passed", "skipped"]
    report.write_text(report.read_text().replace("<skipped/>", ""))
    assert summarize(report, {"group": ("sample",)}, [])["group"]["passed"]
