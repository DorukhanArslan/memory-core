from copy import deepcopy
import hashlib

import pytest

from scripts.compare_nov10_session_reset import BASENAME, compare, fixtures, observe_sdk


@pytest.mark.parametrize("fixture", fixtures(), ids=lambda fixture: fixture["id"])
def test_real_sdk_reset_bytes_trust_and_collision_schedule(fixture, tmp_path):
    observed = observe_sdk(fixture, tmp_path)
    checks = compare(fixture, observed, observed)
    if fixture["schedule"] == "concurrent":
        # An SDK-only packet cannot supply the native kernel receipt.
        assert checks.pop("nativeExclusivePublication") is False
    if fixture["id"] == "two-simultaneous-resets":
        # Identity of each complete legacy diagnostic note, including its source
        # and session binding (3a287e8, reset-release-comparison.json).
        for path, digest in [
            (BASENAME + ".md", "f60c8d9f8c4c2ed13a1b9547cd957888ddb7877f1e77b221824b89159aff94b2"),
            (BASENAME + "-2.md", "7b4386117f7ba6d25814101f3cf8a46543a16aea925c765a617db9db0f865bb7"),
        ]:
            assert hashlib.sha256(bytes.fromhex(observed["files"][path])).hexdigest() == digest
        broken = deepcopy(observed)
        broken["provenance"][BASENAME + ".md"]["sessionId"] = "wrong"
        assert not compare(fixture, broken, broken)["nativeTrustBoundToNoteAndSession"]
    elif fixture["timezone"] != "UTC":
        note = bytes.fromhex(next(iter(observed["files"].values()))).decode()
        assert 'user: "İlk satır.\\nuser: \\"alıntı\\"' in note
        assert 'assistant: "Ayrı yanıt."' in note
    assert all(checks.values())
