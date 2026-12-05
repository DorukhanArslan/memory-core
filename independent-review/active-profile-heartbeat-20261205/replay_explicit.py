"""Rerun the original four-case script against relocated copies of its inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import sys
import tarfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("sdk-root", "release-root", "node", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    sdk = args.sdk_root.resolve()
    release = args.release_root.resolve()
    node = args.node.resolve()
    out = args.output.resolve()
    with tarfile.open(Path(__file__).with_name("explicit-python-repair.tar.xz")) as archive:
        script = archive.extractfile("observe.py").read()
        recorded = archive.extractfile("summary.json").read()
    if digest(recorded) != "c3c0b58b5e9fad37eae9da71ab2d9c839fe9509d9afab4bdd83869982968b7ca":
        raise ValueError("Original observation differs")
    original = json.loads(recorded)
    if digest(script) != original["driverSha256"]:
        raise ValueError("Original driver differs")
    for name, expected in original["sourceSha256"].items():
        if digest((sdk / "memory_core" / name).read_bytes()) != expected:
            raise ValueError("SDK source differs: " + name)
    build = json.loads((release / "dist" / "build-info.json").read_bytes())
    if (build["commit"] != "bcfc88812a35243893585dbeca87ca41b48272ca"
            or digest((release / "openclaw.mjs").read_bytes()) != "aa8606ca0d62ff133ef5b7bd2323ec8ff3f8eb384404399cd5e742918d63b0a1"
            or digest(node.read_bytes()) != "b2959781cc5a74c357ffa02367efa8a0330cbb1c9cb347732fdfaaaca381cbcd"):
        raise ValueError("OpenClaw release entry or Node differs")

    out.mkdir(parents=True, exist_ok=False)
    tools = out / "bin"
    tools.mkdir()
    (tools / "openclaw").symlink_to(release / "openclaw.mjs")
    (tools / "node").symlink_to(node)
    driver = out / "observe.py"
    driver.write_bytes(script)
    sys.path.insert(0, str(sdk))
    main_operation = runpy.run_path(str(driver))["main"]
    # Only the original measurement machine's two installation paths are relocated.
    main_operation.__globals__.update(SOURCE=sdk, BIN=tools)
    main_operation()


if __name__ == "__main__":
    main()
