"""Compare committed rows after a revoked publication and a process death before commit."""

import json
import multiprocessing
import os
from pathlib import Path

import pytest

from memory_remains import FeatureFlags, MemoryConfig
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


def rows(db):
    return [[path, line] for path, text in db.execute("SELECT path,text FROM chunks ORDER BY path,start_line")
            for line in text.splitlines()]


def open_store(root):
    config = MemoryConfig(root / "workspace", store_path=root / "sdk.sqlite", flags=FeatureFlags(vector_search=False))
    return config, MemoryWorkspace(config.workspace_dir, index_sources=("memory",))


def write(workspace, text):
    directory = workspace.root / "memory"
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("first", "second"):
        (directory / f"{name}.md").write_text(f"{text} 1\n{text} 2", encoding="utf-8")


class InterruptedStore(SQLiteMemoryStore):
    def __init__(self, config, marker, *, crash):
        super().__init__(config, None)
        self.marker, self.crash = marker, crash

    def publish_prepared_index(self, prepared, expected_revision, *, on_begin=None, with_commit=None, **kwargs):
        def begin(db):
            nonlocal connection
            connection = db
            if on_begin:
                on_begin(db)

        def before_commit(commit):
            def interrupt():
                assert connection.in_transaction
                self.marker.write_text(json.dumps({"revision": self.index_revision(db=connection),
                                                   "rows": rows(connection)}))
                if self.crash:
                    os._exit(73)
                raise InterruptedError("publication revoked")
            if with_commit:
                with_commit(interrupt)
            else:
                interrupt()

        connection = None
        return super().publish_prepared_index(prepared, expected_revision, on_begin=begin,
                                              with_commit=before_commit, **kwargs)


def interrupted(root, crash):
    config, workspace = open_store(root)
    store = InterruptedStore(config, root / "sdk-staged.json", crash=crash)
    store.reindex(workspace, force=True)


def committed(config):
    store = SQLiteMemoryStore(config, None)
    with store.connect() as db:
        return {"revision": store.index_revision(db=db), "rows": rows(db)}


@pytest.mark.skipif(os.name == "nt", reason="The pinned crash worker uses SIGKILL")
def test_reopen_and_retry_after_revocation_and_before_commit_exit(tmp_path: Path, run_openclaw_probe):
    config, workspace = open_store(tmp_path)
    write(workspace, "original")
    SQLiteMemoryStore(config, None).reindex(workspace)
    observed = {"initial": committed(config)}
    write(workspace, "discarded")
    with pytest.raises(InterruptedError, match="publication revoked"):
        interrupted(tmp_path, False)
    observed["revoked"] = committed(config)
    (tmp_path / "sdk-staged.json").unlink()
    process = multiprocessing.get_context("spawn").Process(target=interrupted, args=(tmp_path, True))
    process.start()
    try:
        process.join(20)
    finally:
        if process.is_alive():
            process.kill()
            process.join()
    assert process.exitcode == 73
    observed["inTransaction"] = json.loads((tmp_path / "sdk-staged.json").read_text())
    observed["reopened"] = committed(config)
    write(workspace, "replacement")
    SQLiteMemoryStore(config, None).reindex(workspace)
    observed["retry"] = committed(config)
    assert observed["revoked"] == observed["initial"] == observed["reopened"]
    assert observed["retry"]["revision"] == observed["reopened"]["revision"] + 1
    assert [line for _, line in observed["inTransaction"]["rows"]] == ["discarded 1", "discarded 2"] * 2
    run_openclaw_probe(tmp_path, "extensions/memory-core/src/memory", "openclaw_index_recovery.probe.ts",
                       RECOVERY_CASE_DIR=str(tmp_path), OPENCLAW_STATE_DIR=str(tmp_path / "state"))
    assert observed == json.loads((tmp_path / "reference.json").read_bytes())
