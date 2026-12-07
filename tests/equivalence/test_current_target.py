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
        return {name: ["child result"] if not different or native else [] for name in compare.OBSERVATIONS}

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
