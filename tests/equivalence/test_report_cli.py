"""The acceptance CLI must retain complete original Unicode observations."""
import json
import sys

from equivalence.redaction_fixtures import source_policy_fixtures
from scripts import check_equivalence


def test_report_retains_literal_surrogates_and_full_mismatch_without_changing_status(
    tmp_path, monkeypatch, capsys,
):
    fixture = next(row for row in source_policy_fixtures()
                   if row["id"].endswith("unicode-literal-lone-surrogate"))
    report = {
        "mode": "full", "status": "mismatched", "summary": {"mismatched": 1},
        "errors": [], "fullScopePassed": False,
        "cases": [{"id": fixture["id"], "status": "mismatched",
                   "input": fixture["input"], "native": "\ud800 left \udfff",
                   "python": "İstanbul 😀", "differences": ["actual retained mismatch"]}],
    }
    monkeypatch.setattr(check_equivalence, "run_suite", lambda **kwargs: (report, 1))
    destination = tmp_path / "new" / "report.json"
    monkeypatch.setattr(sys, "argv", [
        "check_equivalence.py", "--target", "v2026.9.9", "--reference", str(tmp_path), "--node", str(tmp_path / "node"),
        "--report", str(destination),
    ])

    assert check_equivalence.main() == 1
    assert json.loads(destination.read_text(encoding="utf-8")) == report
    output = capsys.readouterr()
    assert not output.err
    summary = json.loads(output.out)
    assert summary["fullScopePassed"] is False
    assert summary["mismatchedCaseIds"] == [fixture["id"]]
    assert summary["blockedCaseIds"] == []
    assert "İstanbul" not in output.out and "actual retained mismatch" not in output.out
