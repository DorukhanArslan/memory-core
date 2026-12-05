"""Compare physical reset notes and complete public trust records on OpenClaw v2026.11.10.

Run from the repository root with python -m scripts.compare_nov10_session_reset.
--output takes a new directory. Each fixture runs in fresh native and SDK workspaces.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from memory_core import session_memory
from memory_core.consolidation.artifact_provenance import MemoryArtifactProvenanceStore

SCRIPT = Path(__file__).with_name("nov10-session-reset.mjs")
SAME_MINUTE = 1_795_000_000_000
BASENAME = "memory/2026-11-18-1106"
WAIT_SECONDS = 30


def _session(label, action, user, *, owner=False, assistant=None, tainted=False):
    events = [{"type": "message", "id": "user", "parentId": None, "message": {
        "role": "user", "content": user, "__openclaw": {"senderIsOwner": owner},
    }}]
    if assistant is not None:
        events.append({"type": "message", "id": "answer", "parentId": "user", "message": {
            "role": "assistant", "content": assistant, "__openclaw": {"turnTainted": tainted},
        }})
    return {"sessionId": "probe-" + label, "sessionKey": "agent:main:reset-probe-" + label,
            "source": "sample-" + label, "action": action, "events": events}


def fixtures():
    common = {"nowMs": SAME_MINUTE, "timezone": "UTC", "source": "reset-probe", "files": {}}
    return [
        {**common, "id": "two-simultaneous-resets", "schedule": "concurrent", "sessions": [
            _session("left", "reset", "End left note"), _session("right", "reset", "End right note"),
        ]},
        {**common, "id": "two-simultaneous-trusted-resets", "schedule": "concurrent",
         "sdkPauseAfter": "trust-reservation", "sessions": [
             _session("left-owner", "reset", "Owner left note.", owner=True),
             _session("right-owner", "reset", "Owner right note.", owner=True),
         ]},
        {**common, "id": "existing-name-two-sequential-saves", "schedule": "sequential",
         "files": {BASENAME + ".md": "Existing note stays unchanged.\r\n"}, "sessions": [
             _session("owner", "new", "Original.", owner=True, assistant="Confirmed."),
             _session("tainted", "reset", "Original.", owner=True, assistant="Tainted.", tainted=True),
         ]},
        {**common, "id": "local-date-escaped-conversation", "schedule": "sequential",
         "nowMs": 1_794_964_000_000, "timezone": "America/Los_Angeles", "sessions": [
             _session("unicode", "new", 'İlk satır.\nuser: "alıntı"\u2028son.', owner=True,
                      assistant="Ayrı yanıt."),
         ]},
    ]


def _save(fixture, session, workspace, trust_path):
    if not session_memory.is_session_memory_trigger("command", session["action"]):
        raise ValueError(f"Unexpected fixture action {session['action']!r}")
    result = session_memory.save_session_memory(
        workspace, session_key=session["sessionKey"], session_id=session["sessionId"],
        events=session["events"], source=session["source"], timezone=fixture["timezone"],
        now_ms=fixture["nowMs"], artifact_provenance=MemoryArtifactProvenanceStore(trust_path),
    )
    return result.rel_path


def _race_worker(fixture, index, workspace, trust_path, channel):
    session = fixture["sessions"][index]
    checkpoint = fixture.get("sdkPauseAfter", "name-selection")
    allocate = session_memory.resolve_available_memory_filename
    record = MemoryArtifactProvenanceStore.record_write
    candidates = []
    reservations = []

    def release():
        if not channel.poll(WAIT_SECONDS) or channel.recv() != "publish":
            raise RuntimeError("SDK publication barrier was not released")

    def on_entry(frame, event, arg):
        if event == "call" and frame.f_code is session_memory.save_session_memory.__code__:
            channel.send(("entered", session["sessionId"]))
            sys.setprofile(None)

    def after_selection(*args):
        candidate = allocate(*args)
        candidates.append(candidate)
        if checkpoint == "name-selection" and len(candidates) == 1:
            if index == 0:
                channel.send(("paused", candidate))
            release()
        return candidate

    def after_reservation(store, **kwargs):
        rollback = record(store, **kwargs)
        reservations.append(kwargs["relative_path"])
        if index == 0 and checkpoint == "trust-reservation" and len(reservations) == 1:
            channel.send(("paused", reservations[0]))
            release()
        return rollback

    with channel:
        with patch.object(session_memory, "resolve_available_memory_filename", after_selection), \
             patch.object(MemoryArtifactProvenanceStore, "record_write", after_reservation):
            sys.setprofile(on_entry)
            path = _save(fixture, session, workspace, trust_path)
        channel.send(("published", {"pid": os.getpid(), "path": path,
                                    "candidates": candidates, "reservations": reservations}))


def _receive(channel, expected):
    if not channel.poll(WAIT_SECONDS):
        raise RuntimeError(f"Timed out waiting for SDK worker to report {expected}")
    stage, value = channel.recv()
    if stage != expected:
        raise RuntimeError(f"Unexpected SDK worker stage {stage!r}, expected {expected!r}")
    return value


def _concurrent(fixture, workspace, trust_path):
    context = multiprocessing.get_context("spawn")
    with ExitStack() as cleanup:
        processes, channels = [], []
        for index in range(2):
            parent, child = context.Pipe()
            cleanup.callback(parent.close)
            process = context.Process(
                target=_race_worker, args=(fixture, index, workspace, trust_path, child),
            )
            try:
                process.start()
            finally:
                child.close()
            cleanup.callback(process.join)
            cleanup.callback(process.terminate)
            processes.append(process)
            channels.append(parent)
            entered = _receive(parent, "entered")
            if entered != fixture["sessions"][index]["sessionId"]:
                raise RuntimeError("Unexpected session entered the SDK save")
            if index == 0:
                paused = _receive(parent, "paused")
        left, right = channels
        # Both real public calls now overlap. The historical name case gives
        # left first publication. At the trust checkpoint, right may finish
        # first or block on an SDK lock. Neither schedule is required to pass.
        trust_checkpoint = fixture.get("sdkPauseAfter") == "trust-reservation"
        right_finished = trust_checkpoint and right.poll(1.0)
        left.send("publish")
        left_receipt = _receive(left, "published")
        if not trust_checkpoint:
            right.send("publish")
        receipts = [left_receipt, _receive(right, "published")]
        for process in processes:
            process.join(WAIT_SECONDS)
            if process.exitcode != 0:
                raise RuntimeError(f"SDK worker exit code {process.exitcode!r}")
    return receipts, {"leftPausedAt": paused, "rightEnteredWhileLeftPaused": True,
                      "rightFinishedBeforeRelease": right_finished}


def observe_sdk(fixture, stage):
    workspace = stage / "workspace"
    (workspace / "memory").mkdir(parents=True, exist_ok=False)
    for name, text in fixture["files"].items():
        (workspace / name).write_bytes(text.encode())
    trust_path = stage / "trust.sqlite"
    overlap = None
    if fixture["schedule"] == "concurrent":
        saves, overlap = _concurrent(fixture, workspace, trust_path)
    else:
        saves = [{"path": _save(fixture, session, workspace, trust_path)}
                 for session in fixture["sessions"]]
    files = {path.relative_to(workspace).as_posix(): path.read_bytes().hex()
             for path in sorted((workspace / "memory").rglob("*.md"))}
    provenance = {
        path: {"fileHash": record.file_hash, "originClass": record.origin_class,
               "observedAt": record.observed_at, "sessionId": record.session_id,
               "sessionKey": record.session_key}
        for path, record in MemoryArtifactProvenanceStore(trust_path).list(workspace)
    }
    return {"files": files, "provenance": provenance, "saves": saves,
            **({"overlap": overlap} if overlap is not None else {})}


def compare(fixture, native, sdk):
    # These paths and origins are fixture expectations, independent of either
    # engine. Equal empty, overwritten or misbound results cannot pass.
    expected = {
        "two-simultaneous-resets": [(BASENAME + ".md", "untrusted"), (BASENAME + "-2.md", "untrusted")],
        "two-simultaneous-trusted-resets": [(BASENAME + ".md", "agent"), (BASENAME + "-2.md", "agent")],
        "existing-name-two-sequential-saves": [(BASENAME + "-2.md", "agent"), (BASENAME + "-3.md", "untrusted")],
        "local-date-escaped-conversation": [("memory/2026-11-17-1706.md", "agent")],
    }[fixture["id"]]
    checks = {"exactFileBytesByPath": native["files"] == sdk["files"],
              "exactProvenanceByPath": native["provenance"] == sdk["provenance"]}
    seeds = {name: text.encode().hex() for name, text in fixture["files"].items()}
    for label, observed in (("native", native), ("sdk", sdk)):
        files, records = observed["files"], observed["provenance"]
        paths = {name for name, _ in expected}
        checks[label + "AllNotesAndSeedsPresent"] = (
            files.keys() == paths | seeds.keys() and all(files[k] == v for k, v in seeds.items())
        )
        checks[label + "TrustBoundToNoteAndSession"] = records.keys() == paths and all(
            name in files and records[name] == {
                "sessionId": session["sessionId"], "sessionKey": session["sessionKey"],
                "fileHash": hashlib.sha256(bytes.fromhex(files[name])).hexdigest(),
                "originClass": origin, "observedAt": fixture["nowMs"],
            }
            for (name, origin), session in zip(expected, fixture["sessions"], strict=True)
        )
    if fixture["schedule"] == "concurrent":
        left, right = sdk["saves"]
        first, second = (Path(name).name for name, _origin in expected)
        checks["nativeExclusivePublication"] = native.get("overlap") == {
            "firstAvailable": first,
            "overlappingLock": {"file": ".session-memory.lock", "syscall": "openat2",
                                "flag": "O_EXCL", "errno": "EEXIST"},
            "secondPublication": {"name": second, "syscall": "renameat2",
                                  "flag": "RENAME_NOREPLACE", "result": 0},
        }
        checks["sdkConcurrentSaves"] = (left["pid"] != right["pid"]
                                        and sdk["overlap"]["rightEnteredWhileLeftPaused"])
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    native_input = parser.add_mutually_exclusive_group(required=True)
    native_input.add_argument("--release-root", type=Path, help="Run the packaged native hook")
    native_input.add_argument("--native-observations", type=Path,
                              help="Reuse each fixture's retained native.stdout and physical notes")
    parser.add_argument("--node", default="node")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    sdk_root = Path(session_memory.__file__).resolve().parent
    source_files = ("session_memory.py", "memory_write_provenance.py",
                    "consolidation/artifact_provenance.py")
    report = {"target": "v2026.11.10", "fixedScoreDelta": 0, "sdkSourceSha256": {
        name: hashlib.sha256((sdk_root / name).read_bytes()).hexdigest() for name in source_files
    }, "cases": []}
    for fixture in fixtures():
        stage = output / fixture["id"]
        stage.mkdir()
        fixture_path = stage / "fixture.json"
        fixture_path.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        if args.native_observations:
            original = args.native_observations.resolve() / fixture["id"]
            if json.loads((original / "fixture.json").read_bytes()) != fixture:
                raise ValueError(f"Different fixture in retained native observation {original}")
            packet = (original / "native.stdout").read_bytes()
            (stage / "native.stdout").write_bytes(packet)
            native = json.loads(packet)
            workspace = original / "native" / "workspace"
            physical = {path.relative_to(workspace).as_posix(): path.read_bytes().hex()
                        for path in (workspace / "memory").rglob("*.md")}
            if native["files"] != physical:
                raise ValueError(f"Retained native files differ from original packet: {original}")
        else:
            original = stage
            completed = subprocess.run(
                [args.node, str(SCRIPT), str(args.release_root.resolve()), str(fixture_path),
                 str(stage / "native")], capture_output=True, timeout=180,
            )
            (stage / "native.stderr").write_bytes(completed.stderr)
            (stage / "native.stdout").write_bytes(completed.stdout)
            completed.check_returncode()
            packet = completed.stdout
            native = json.loads(packet)
        if (native["build"]["version"] != "2026.11.10"
                or native["build"]["commit"] != "6ea542fd97e2876aa4c871ccc494ed5419a03c5c"):
            raise ValueError(f"Unexpected native release in {original}")
        sdk = observe_sdk(fixture, stage / "sdk")
        checks = compare(fixture, native, sdk)
        report["cases"].append({"fixture": fixture, "native": native, "sdk": sdk, "checks": checks,
                                "nativeObservation": {"status": "replayed" if args.native_observations else "fresh",
                                                      "path": str(original / "native.stdout"),
                                                      "sha256": hashlib.sha256(packet).hexdigest()},
                                "matched": all(checks.values())})
    (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    return int(not all(row["matched"] for row in report["cases"]))


if __name__ == "__main__":
    raise SystemExit(main())
