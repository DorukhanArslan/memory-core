"""Regression cases from the atomic-write, workspace-isolation and redaction suites."""

from concurrent.futures import ProcessPoolExecutor
import errno
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import stat
import subprocess
from urllib.parse import quote

import pytest

from equivalence.harness import _validate_reference
from examples.session_tool_result import dispatch_and_persist
from memory_remains import FeatureFlags, HostKit, MemoryConfig, SessionState, TurnUsage, secret_registry
from memory_remains.atomic_publication import (
    MemoryWriteConflictError,
    commit_memory_content,
    hash_memory_content,
)
from memory_remains.live import SubjectMemory
from memory_remains.redact import redact_sensitive_text
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.turn_tool_dispatch import TurnTool


ROOT = Path(__file__).resolve().parents[2]
DAY = "memory/2026-09-05.md"
SECRET = 'pa"ss\\word+fixture'
FORMS = [SECRET, quote(SECRET, safe=""), json.dumps(SECRET)[1:-1]]
SECRET_TEXTS = [f"public {form} end" for form in FORMS]
MASKED_TEXTS = [f"public {form[:6]}…{form[-4:]} end" for form in FORMS]


@pytest.fixture(scope="module", params=["sdk", "openclaw"])
def native(request):
    if request.param == "sdk":
        return None
    checkout = os.environ.get("OPENCLAW_ORACLE_REPO")
    if not checkout:
        pytest.skip("Set OPENCLAW_ORACLE_REPO to run the pinned OpenClaw checks")
    pin = json.loads((ROOT / "equivalence/reference.json").read_bytes())
    node_path = shutil.which("node")
    assert node_path, "Install the pinned Node release to run the OpenClaw checks"
    node = Path(node_path)
    reference = _validate_reference(Path(checkout).resolve(), node, pin)
    assert reference["tree"] == pin["tree"] and reference["nodeVersion"] == "v" + pin["releaseNode"]

    def observe(directory, case, **data):
        result = subprocess.run(
            [
                node,
                "--import=tsx",
                Path(__file__).with_name("openclaw_memory_safeguards.mjs"),
                case,
                directory,
            ],
            input=json.dumps(data),
            cwd=checkout,
            text=True,
            capture_output=True,
            timeout=120,
            env={
                "HOME": str(directory),
                "TZ": "UTC",
                "PATH": str(node.parent) + os.pathsep + os.defpath,
                "OPENCLAW_STATE_DIR": str(directory / "state"),
                "OPENCLAW_CONFIG_PATH": str(directory / "config.json"),
            },
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    return observe


def test_interrupted_promotion_restores_original_bytes_before_retry(tmp_path, native, monkeypatch):
    original = "# Memory\n\n- original\n"
    replacement = "replacement text that extends beyond the original end\n"
    partial = replacement[: len(original) + 3]
    target = tmp_path / "MEMORY.md"
    target.write_text(original, encoding="utf-8")
    target.chmod(0o640)
    if native:
        observed = native(
            tmp_path,
            "interrupted-write",
            original=original,
            replacement=replacement,
            partial=partial,
        )
    else:
        real_write = os.write
        target_stat = target.stat()
        observed = {}

        def refuse_replace(src, dst):
            assert Path(dst) == target
            raise PermissionError(errno.EACCES, "rename refused")

        def interrupt_write(fd, data):
            if os.path.samestat(os.fstat(fd), target_stat):
                assert "partial" not in observed
                real_write(fd, data[: len(partial)])
                observed["partial"] = target.read_text(encoding="utf-8")
                raise OSError(errno.EFBIG, "interrupted in-place write")
            return real_write(fd, data)

        def commit():
            commit_memory_content(
                target,
                expected_content=original,
                expected_hash=hash_memory_content(original),
                content=replacement,
                allow_in_place_fallback=True,
            )

        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", refuse_replace)
            patch.setattr(os, "write", interrupt_write)
            with pytest.raises(OSError) as error:
                commit()
            assert error.value.errno == errno.EFBIG
        observed["restored"] = target.read_bytes().hex()
        observed["files"] = sorted(p.name for p in tmp_path.iterdir())
        commit()
    assert observed == {
        "partial": partial,
        "restored": original.encode().hex(),
        "files": ["MEMORY.md"],
    }
    assert target.read_bytes() == replacement.encode()
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


@pytest.mark.parametrize("replacement", ["stale replacement\n", None], ids=["replace", "delete"])
def test_stale_writer_preserves_the_winning_edit(tmp_path, native, replacement):
    original = "# Memory\n\n- original\n"
    winner = "# External edit\n"
    target = tmp_path / "MEMORY.md"
    target.write_bytes(winner.encode())
    if native:
        assert (
            native(tmp_path, "stale-write", original=original, replacement=replacement)
            == "MemoryWriteConflictError"
        )
    else:
        with pytest.raises(MemoryWriteConflictError):
            commit_memory_content(
                target,
                content=replacement,
                expected_content=original,
                expected_hash=hash_memory_content(original),
            )
    assert target.read_bytes() == winner.encode()
    assert list(tmp_path.iterdir()) == [target]


def test_subject_search_and_excerpt_remain_isolated_after_update_and_reopen(tmp_path, native):
    notes = {"alice": "Cobalt alice private project.", "bob": "Saffron bob private project."}
    updated = "Juniper alice revised private project."
    queries = ["Cobalt", "Saffron", "Juniper"]
    for owner, text in notes.items():
        path = tmp_path / "subjects" / owner / DAY
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf-8")
    if native:
        snapshots = native(
            tmp_path, "isolation", day=DAY, owners=list(notes), queries=queries, updated=updated
        )
    else:
        config = MemoryConfig(
            tmp_path,
            store_path=tmp_path / "index" / "shared.sqlite",
            citation_mode="off",
            flags=FeatureFlags(vector_search=False),
        )

        def open_subjects(reindex):
            return {
                owner: SubjectMemory.open(
                    workspace_dir=tmp_path,
                    subject_id=owner,
                    config=config,
                    initialize=False,
                    reindex=reindex,
                ).memory
                for owner in notes
            }

        def snapshot(clients):
            rows = {}
            for owner, client in clients.items():
                read = client.get(DAY)
                rows[owner] = {
                    "status": read["status"],
                    "read": read["text"],
                    "hits": [
                        [row["snippet"] for row in client.search(q, corpus="memory")["results"]]
                        for q in queries
                    ],
                }
            return rows

        clients = open_subjects(True)
        denied = clients["alice"].get(str(clients["bob"].config.workspace_dir / DAY))
        assert (denied["code"], denied["text"]) == ("MEMORY_PATH_NOT_ALLOWED", "")
        snapshots = [snapshot(clients)]
        alice = clients["alice"]
        path = alice.config.workspace_dir / DAY
        path.write_text(updated, encoding="utf-8")
        alice.store.reindex(alice.workspace)
        snapshots.append(snapshot(clients))
        path.unlink()
        alice.store.reindex(alice.workspace)
        snapshots.append(snapshot(open_subjects(False)))
    bob = {"status": "ok", "read": notes["bob"], "hits": [[], [notes["bob"]], []]}
    initial = {"status": "ok", "read": notes["alice"], "hits": [[notes["alice"]], [], []]}
    revised = {"status": "ok", "read": updated, "hits": [[], [], [updated]]}
    deleted = {"status": "not_found", "read": "", "hits": [[], [], []]}
    assert snapshots == [{"alice": alice, "bob": bob} for alice in (initial, revised, deleted)]


def _dispatch_registered_tool(workspace):
    # The registry belongs to the writer process. Only the catalog survives its exit.
    secret_registry.register_secret_value_for_redaction(SECRET)
    text = " | ".join(SECRET_TEXTS)

    def lookup(call_id, arguments):
        return {"content": [{"type": "text", "text": text}], "details": {"note": text}}

    result = dispatch_and_persist(
        workspace,
        TurnTool("lookup", lookup),
        {"id": "lookup-1", "name": "lookup", "arguments": {}},
        session_id="redaction-fixture",
        session_key="agent:main:dm:redaction",
        turn_id="turn-1",
        now_ms=1000,
    )
    return result["liveMessage"]["content"], result["telemetry"]


def _mask_registered_values():
    secret_registry.register_secret_value_for_redaction(SECRET)
    return [redact_sensitive_text(text, mode="off") for text in SECRET_TEXTS]


def _in_fresh_process(function, *args):
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        return pool.submit(function, *args).result(timeout=30)


def test_registered_values_are_masked_even_when_pattern_matching_is_off(tmp_path, native):
    if native:
        observed = native(tmp_path, "redaction", secret=SECRET, texts=SECRET_TEXTS)
    else:
        observed = _in_fresh_process(_mask_registered_values)
    assert observed == MASKED_TEXTS


def test_sdk_tool_result_stays_masked_after_writer_exits(tmp_path):
    live_content, telemetry = _in_fresh_process(_dispatch_registered_tool, tmp_path)
    reader = MemorySessionCatalog(tmp_path / "session-catalog.sqlite")
    snapshot = reader.read_transcript("redaction-fixture", session_key="agent:main:dm:redaction")
    (saved,) = [event["message"] for event in snapshot.events if event.get("type") == "message"]
    expected = " | ".join(MASKED_TEXTS)
    assert live_content == [{"type": "text", "text": expected}]
    for result in (telemetry, saved):
        assert result["content"] == [{"type": "text", "text": expected}]
        assert result["details"]["note"] == expected


def _flush_write(root, day, content):
    config = MemoryConfig(workspace_dir=root, flags=FeatureFlags(vector_search=False))
    kit = HostKit.open(root, config=config, now_ms=lambda: 1_796_860_800_000)
    session = SessionState(session_id="s1", session_key="agent:main:main",
                           entry={"sessionId": "s1", "compactionCount": 0})
    record = kit.after_turn(session, transcript=[{"role": "user", "content": "Save the note."}],
                            usage=TurnUsage(176_000, 10))
    assert record.flush is not None and record.flush.target == day
    receipt = record.flush.dispatch("write", {"path": day, "content": content})
    # Exit before acknowledging the flush cycle, including after a committed write.
    if receipt["status"] == "error":
        return receipt["error"]
    assert receipt["details"] == {"changed": True}
    return "appended"


def test_flush_retry_after_writer_exit_preserves_one_copy(tmp_path, native):
    day = "memory/2026-12-10.md"
    target = tmp_path / day
    target.parent.mkdir()
    seed = "Operator note.\n\n"
    first = "- Birch uses port 8421.\n"
    control = "- Cedar uses port 8120.\n"
    target.write_bytes(seed.encode())
    rejected = (
        "Memory flush content repeats saved note text. Nothing was appended. "
        "Retry with only new content; do not include existing entries or a complete rewritten note."
    )
    for content, receipt, expected in [
        (first, "appended", seed + first),
        (first, rejected, seed + first),
        (control, "appended", seed + first + control),
    ]:
        if native:
            observed = native(tmp_path, "flush-write", day=day, content=content)
        else:
            observed = _in_fresh_process(_flush_write, tmp_path, day, content)
        assert observed == receipt
        assert target.read_bytes() == expected.encode()
