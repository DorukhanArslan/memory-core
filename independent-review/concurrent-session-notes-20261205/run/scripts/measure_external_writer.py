"""Measure an ordinary third-party note that takes a name after the first hook finds it free."""
import argparse
import hashlib
import json
import multiprocessing
from pathlib import Path
import subprocess
import time

import compare_nov10_session_reset as probe
from memory_core import session_memory
from memory_core.consolidation.artifact_provenance import MemoryArtifactProvenanceStore


EXTERNAL = b"Note added by a different application.\n"


def save_external(workspace, candidate):
    path = workspace / "memory" / candidate
    with path.open("xb") as writer:
        writer.write(EXTERNAL)


def files(workspace):
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted((workspace / "memory").glob("*.md"))}


def observe_native(output, node, release, fixture_file):
    stage = output / "native"
    marker = stage / "name-available"
    resumed = stage / "resume"
    stdout_file = output / "native.stdout"
    args = [str(node), str(probe.SCRIPT), str(release), str(fixture_file), str(stage)]
    with stdout_file.open("w") as stdout, (output / "native.stderr").open("w") as stderr:
        worker = subprocess.Popen(args, stdout=stdout, stderr=stderr)
        try:
            deadline = time.monotonic() + 55
            while not marker.exists() or not marker.stat().st_size:
                if worker.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("The release hook did not report a vacant name")
                time.sleep(.005)
            candidate = marker.read_text()
            if resumed.exists():
                raise RuntimeError("The release hook already resumed")
            save_external(stage / "workspace", candidate)
            if resumed.exists():
                raise RuntimeError("The independent write crossed the scheduling barrier")
            if worker.wait(90) != 0:
                raise RuntimeError("The real hook driver failed; see native.stderr")
        finally:
            if worker.poll() is None:
                worker.terminate()
                worker.wait(15)
    packet = json.loads(stdout_file.read_text())
    errors = [row.get("1", {}).get("errorMessage") for line in (stage / "native.log").read_text().splitlines()
              if isinstance((row := json.loads(line)).get("1"), dict) and "Failed to save session memory" in line]
    state = {"files": files(stage / "workspace"), "provenance": packet["provenance"],
             "firstAvailable": candidate, "overlap": packet["overlap"], "hookErrors": errors}
    return packet["build"], state


def observe_sdk(output, fixture, candidate):
    stage = output / "sdk"
    workspace = stage / "workspace"
    trust = stage / "trust.sqlite"
    (workspace / "memory").mkdir(parents=True)
    processes = []
    ctx = multiprocessing.get_context("spawn")
    try:
        for index, session in enumerate(fixture["sessions"]):
            channel, other = ctx.Pipe()
            process = ctx.Process(target=probe._race_worker, args=(fixture, index, workspace, trust, other))
            process.start()
            other.close()
            processes.append((process, channel))
            if probe._receive(channel, "entered") != session["sessionId"]:
                raise RuntimeError("Unexpected SDK session identity")
            if index == 0 and probe._receive(channel, "paused") != candidate:
                raise RuntimeError("The first SDK session selected a different name")
        save_external(workspace, candidate)
        saves = []
        for process, channel in processes:
            channel.send("publish")
            saves.append(probe._receive(channel, "published"))
            process.join(30)
            if process.exitcode != 0:
                raise RuntimeError("The SDK writer did not finish successfully")
    finally:
        for process, channel in processes:
            if process.is_alive():
                process.terminate()
            process.join(10)
            channel.close()
    owners = {name: {"sessionId": rec.session_id, "sessionKey": rec.session_key,
                     "originClass": rec.origin_class, "fileHash": rec.file_hash, "observedAt": rec.observed_at}
              for name, rec in MemoryArtifactProvenanceStore(trust).list(workspace)}
    return {"files": files(workspace), "provenance": owners, "saves": saves}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    fixture = next(row for row in probe.fixtures() if row["id"] == "two-simultaneous-resets")
    fixture_file = output / "fixture.json"
    fixture_file.write_text(json.dumps(fixture, ensure_ascii=False) + "\n")
    build, native = observe_native(output, args.node.resolve(), args.release_root.resolve(), fixture_file)
    sdk = observe_sdk(output, fixture, native["firstAvailable"])
    sdk_root = Path(session_memory.__file__).resolve().parents[1]
    sdk_commit = subprocess.check_output(["git", "-C", str(sdk_root), "rev-parse", "HEAD"], text=True).strip()
    report = {"sdkCommit":sdk_commit,"sdkFileSha256":hashlib.sha256(Path(session_memory.__file__).read_bytes()).hexdigest(),
              "release":build,"externalFileSha256":hashlib.sha256(EXTERNAL).hexdigest(),
              "native":native,"sdk":sdk,"sameNotes":native["files"] == sdk["files"],
              "sameProvenance":native["provenance"] == sdk["provenance"]}
    (output / "receipt.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k:report[k] for k in ("sdkCommit","sameNotes","sameProvenance")}))
    return 0 if report["sameNotes"] and report["sameProvenance"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
