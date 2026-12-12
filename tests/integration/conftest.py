"""Run paired integration probes in the pinned checkout and an isolated home."""

from functools import cache
import os
from pathlib import Path
import shutil

import pytest

from equivalence.harness import _validate_reference
from equivalence.targets.current.compare import PIN, _run_native_suite


@pytest.fixture(scope="session")
def run_openclaw_probe():
    @cache
    def runtime():
        location = os.environ.get("OPENCLAW_ORACLE_REPO")
        if not location:
            pytest.skip("Set OPENCLAW_ORACLE_REPO to run the pinned OpenClaw comparison")
        checkout = Path(location).resolve()
        node = Path(shutil.which("node") or "")
        reference = _validate_reference(checkout, node, PIN)
        assert reference["tree"] == PIN["tree"] and reference["nodeVersion"] == "v" + PIN["releaseNode"]
        return checkout, node

    def run(root, suite, spec, **inputs):
        checkout, node = runtime()
        env = {"HOME": str(root), "PATH": str(node.parent) + os.pathsep + os.defpath, "TZ": "UTC", **inputs}
        _run_native_suite(checkout, node, env, suite, Path(__file__).with_name(spec), "--pool=forks")

    return run
