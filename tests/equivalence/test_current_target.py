import json
import sys

import pytest

from equivalence.targets.current import compare
from memory_core.config import MemoryConfig
from memory_core.index.identity import chunking_version
from scripts import check_equivalence


def test_current_target_does_not_fall_back_to_september(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(compare, "run", lambda *args, **kwargs: called.append((args, kwargs)) or 1)
    monkeypatch.setattr(sys, "argv", ["check_equivalence", "--reference", str(tmp_path), "--node", "node",
                                     "--release-archive", "openclaw.tgz", "--report", "result.json"])
    assert check_equivalence.main() == 1
    assert called[0][0][0] == tmp_path and called[0][1] == {"smoke": False}
    config = MemoryConfig(workspace_dir=tmp_path, openclaw_version=compare.PIN["tag"])
    assert chunking_version(config.openclaw_version) == 7


@pytest.mark.parametrize(("smoke", "different", "code"), [(False, False, 1), (True, True, 1), (True, False, 0)])
def test_bounded_comparisons_retain_differences_and_do_not_score_full_parity(tmp_path, monkeypatch,
                                                                            smoke, different, code):
    identity = {"tree": compare.PIN["tree"], "nodeVersion": "v" + compare.PIN["releaseNode"]}
    monkeypatch.setattr(compare, "_validate_reference", lambda *args: identity)
    monkeypatch.setattr(compare, "_command", lambda *args, **kwargs: compare.PIN["tagObject"])
    monkeypatch.setattr(compare, "verify_package", lambda *args: None)
    monkeypatch.setattr(compare, "check_sdk", lambda: {"commit": "sdk"})

    def observe(*args, native):
        return {name: ["child result"] if not different or native else [] for name in compare.OBSERVATIONS}, {}

    monkeypatch.setattr(compare, "observe", observe)
    report = tmp_path / "out.json"
    assert compare.run(tmp_path, tmp_path, tmp_path, tmp_path, report, smoke=smoke) == code
    result = json.loads(report.read_text())
    assert result["fullScopePassed"] is False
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
