"""Compare the current release and the SDK across an actual process restart."""
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from equivalence.harness import ROOT, _command, _same_json, _validate_reference
from equivalence.targets.december_2026.compare import check_sdk

HERE = Path(__file__).resolve().parent
PIN = json.loads((ROOT / "equivalence/reference.json").read_bytes())
FIXTURE = HERE / "sessions.json"
OBSERVATIONS = ("history", "overlappingReads", "restart", "restartAdmission", "followup", "followupAdmission", "compaction", "compactionAppend")


def verify_package(package, archive):
    lock = gzip.decompress((HERE / "npm-lock.json.gz").read_bytes())
    if hashlib.sha256(lock).hexdigest() != PIN["lockSha256"]:
        raise ValueError("Wrong reference dependency lock")
    actual = json.loads((package.parents[1] / "package-lock.json").read_bytes())
    if actual != json.loads(lock) or actual["packages"]["node_modules/openclaw"]["integrity"] != PIN["npmIntegrity"]:
        raise ValueError("Installed dependency lock differs from the release pin")
    with archive.open("rb") as stream:
        integrity = base64.b64encode(hashlib.file_digest(stream, "sha512").digest()).decode()
    if "sha512-" + integrity != PIN["npmIntegrity"]:
        raise ValueError("Wrong OpenClaw release archive")
    # Workers start in other isolates. Verify their installed code as well as the entry modules.
    with tarfile.open(archive, "r|gz") as tar:
        for item in tar:
            relative = Path(item.name).relative_to("package")
            if item.isfile() and (relative.parts[:1] == ("dist",) or relative == Path("package.json")):
                with (package / relative).open("rb") as installed:
                    expected = hashlib.file_digest(tar.extractfile(item), "sha256").digest()
                    if hashlib.file_digest(installed, "sha256").digest() != expected:
                        raise ValueError(f"Installed module differs from release: {relative}")


def observe(directory, checkout, node, package, *, native):
    directory.mkdir()
    env = {
        "HOME": str(directory), "PATH": str(node.parent) + os.pathsep + os.defpath,
        "TZ": "UTC", "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "OPENCLAW_STATE_DIR": str(directory / "state"),
        "OPENCLAW_CONFIG_PATH": str(directory / "config.json"),
    }
    for phase in ("seed", "observe"):
        if native:
            command = [node, "--import=tsx", HERE / "session_probe.mjs", phase, directory, package, FIXTURE]
        else:
            command = [sys.executable, "-m", "equivalence.targets.current.session_probe", phase, directory, FIXTURE]
        proc = subprocess.run(command, cwd=checkout if native else ROOT, env=env,
                              capture_output=True, text=True, timeout=180)
        if proc.returncode:
            raise RuntimeError(f"{'OpenClaw' if native else 'SDK'} {phase} failed: {proc.stderr[-2200:]}")
    rows = json.loads((directory / "observe.json").read_bytes())
    if set(rows) != set(OBSERVATIONS):
        raise ValueError("The session comparison did not return every observation")
    return rows


def run(checkout, node, package, archive, report, *, smoke):
    reference = _validate_reference(checkout, node, PIN)
    if reference["tree"] != PIN["tree"] or reference["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Unexpected source tree or Node version")
    reference["tagObject"] = _command(["git", "rev-parse", "refs/tags/" + PIN["tag"]], cwd=checkout)
    if reference["tagObject"] != PIN["tagObject"]:
        raise ValueError("Unexpected OpenClaw release tag object")
    verify_package(package, archive)
    sdk = check_sdk()
    with tempfile.TemporaryDirectory(prefix="memory-current-") as tmp:
        native = observe(Path(tmp) / "upstream", checkout, node, package, native=True)
        python = observe(Path(tmp) / "sdk", checkout, node, package, native=False)
    cases = {name: {"status": "matched" if _same_json(native[name], python[name]) else "mismatched",
                    "openclaw": native[name], "sdk": python[name]} for name in OBSERVATIONS}
    output = {"mode": "smoke" if smoke else "full", "target": reference, "npmIntegrity": PIN["npmIntegrity"], "sdk": sdk,
              "fixtureSha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
              "scope": "session history, restart and persisted compaction", "fullScopePassed": False,
              "observations": cases}
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(output, indent=2, ensure_ascii=True, allow_nan=False) + "\n")
    print(json.dumps({key: value["status"] for key, value in cases.items()}))
    return 0 if smoke and all(row["status"] == "matched" for row in cases.values()) else 1
