"""Keep the operator's conversation and SDK evidence outside the searchable corpus."""

from __future__ import annotations

import asyncio
import difflib
import json
import sqlite3
import time
from contextlib import closing
from contextvars import copy_context
from queue import Queue
from threading import Thread

from fastapi import HTTPException

from demo.console import as_data
from demo.provider import observe, request_key
from memory_remains.project_name import workspace_state_dir

MAX_DIFF_BYTES = 96 * 1024


def connect(console):
    return sqlite3.connect(workspace_state_dir(console.root) / "console-history.sqlite", timeout=30)


def initialize(console):
    with closing(connect(console)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS turns (
            id INTEGER PRIMARY KEY, session TEXT NOT NULL, data TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS turns_by_session ON turns(session,id)")


def history(console, session, before=None):
    with closing(connect(console)) as db:
        rows = db.execute(
            "SELECT id, data FROM turns WHERE session=? AND id < ? ORDER BY id DESC LIMIT 41",
            (session, before or 2**63 - 1),
        ).fetchall()
    return {
        "turns": [dict(json.loads(data), id=i) for i, data in reversed(rows[:40])],
        "older": len(rows) > 40,
    }


def snapshot(console, files):
    content = {}
    remaining = 2 * 1024 * 1024
    for file in sorted(files, key=lambda f: (not f["source"], f["size"])):
        if file["size"] > min(remaining, MAX_DIFF_BYTES):
            continue
        try:
            content[file["path"]] = console.file(file["path"])["content"]
            remaining -= file["size"]
        except (HTTPException, OSError):
            continue
    return content


def changed_files(console, before, after, originals):
    old = {item["path"]: item for item in before}
    new = {item["path"]: item for item in after}
    changes = []
    for path in sorted(old.keys() | new.keys()):
        if old.get(path, {}).get("revisionTime") == new.get(path, {}).get("revisionTime"):
            continue
        change = {
            "path": path,
            "action": "created" if path not in old else "deleted" if path not in new else "edited",
        }
        changes.append(change)
        if (
            path in old
            and path not in originals
            or new.get(path, {}).get("size", 0) > MAX_DIFF_BYTES
        ):
            continue
        try:
            latest = console.file(path)["content"] if path in new else ""
        except (HTTPException, OSError):
            continue
        change.update(line_diff(originals.get(path, ""), latest))
    return changes


def line_diff(original, latest):
    diff = list(difflib.unified_diff(original.splitlines(), latest.splitlines(), n=2, lineterm=""))
    text = "\n".join(diff[2:82])
    return {"diff": text[:8000], "partial": len(diff) > 82 or len(text) > 8000}


def persist(console, turn):
    with closing(connect(console)) as db, db:
        cursor = db.execute(
            "INSERT INTO turns(session,data) VALUES (?,?)",
            (turn["session"], json.dumps(turn, ensure_ascii=False)),
        )
        turn["id"] = cursor.lastrowid


def file_edit(console, before, saved, start):
    if before["revision"] == saved["revision"]:
        return
    name = saved["path"]
    change = {"path": name, "action": "edited", **line_diff(before["content"], saved["content"])}
    persist(
        console,
        {
            "session": console.state().session_id,
            "name": "edit_document",
            "message": "Edit " + name,
            "arguments": {"path": name},
            "at": int(time.time() * 1000),
            "ms": round((time.monotonic() - start) * 1000),
            "context": [],
            "calls": [],
            "ok": True,
            "result": {"path": name, "revision": saved["revision"]},
            "changes": [change],
        },
    )


def for_display(value, *, limit=16000):
    # Bound displayed collections and long strings before retaining tool evidence.
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "\n[… preview shortened]"
    if isinstance(value, list):
        return [for_display(v, limit=min(limit, 4000)) for v in value[:40]]
    if isinstance(value, dict):
        return {k: for_display(v, limit=limit) for k, v in value.items()}
    return value


def stream_turn(console, name, arguments, message, session, key):
    """Finish an admitted turn even when its browser disconnects."""
    queue = Queue()

    def emit(event):
        queue.put(event)

    def execute():
        with console.lock:
            if console.state().session_id != session:
                emit(
                    {
                        "type": "error",
                        "message": "The session has changed. Reload the conversation.",
                    }
                )
                return
            start = time.monotonic()
            files = console.inventory()
            originals = snapshot(console, files)
            context = [f["path"] for f in files if f["injected"]]
            turn = {
                "name": name,
                "message": message,
                "arguments": arguments,
                "at": int(time.time() * 1000),
                "context": context,
                "calls": [],
                "session": session,
            }
            if name == "redact":
                turn.update(message="Redact sensitive text", arguments={})
            emit({"type": "start", "context": context})

            def observed(event):
                if event["type"] == "tool_end":
                    turn["calls"].append(for_display(event))
                if event["type"] == "prompt":
                    turn["prompt"] = for_display(event["text"])
                emit(event)

            key_token = request_key.set(key)
            trace_token = observe.set(observed)
            try:
                if name not in {"chat", "stream"}:
                    emit({"type": "tool_start", "name": name})
                if name in console.tools:
                    result, receipt = console.run_selected_tool(message, name, arguments)
                    if receipt["status"] == "error":
                        result = {
                            **(result or {}),
                            "status": "error",
                            "failures": receipt["failures"],
                        }
                else:
                    result = console.execute(name, arguments)
                if name == "stream":

                    async def collect():
                        events = []
                        async for item in result:
                            row = as_data(item)
                            events.append(row)
                            emit({"type": "live", "event": row})
                        return {"events": events}

                    output = asyncio.run(collect())
                else:
                    output = result
                # Transcript and tool data are already in the SDK catalog. Avoid copying a
                # complete catalog history into itself when someone inspects a conversation.
                if name == "chat":
                    output = {k: v for k, v in output.items() if k != "calls"}
                turn["result"] = for_display(output)
                turn["ok"] = not (
                    isinstance(output, dict)
                    and (
                        output.get("error")
                        or output.get("unavailable")
                        or output.get("disabled")
                        or output.get("status") == "error"
                    )
                )
            except Exception as exc:
                turn.update(
                    ok=False, error=str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
                )
            finally:
                observe.reset(trace_token)
                request_key.reset(key_token)
            changes = changed_files(console, files, console.inventory(), originals)
            turn.update(changes=changes, ms=round((time.monotonic() - start) * 1000))
            persist(console, turn)
            emit({"type": "done", "turn": turn, "session": console.state().session_id})

    def run():
        try:
            execute()
        except Exception:
            emit(
                {
                    "type": "error",
                    "message": "Could not finish recording the turn. Reload and check the files.",
                }
            )
        finally:
            queue.put(None)

    worker = Thread(target=copy_context().run, args=(run,), daemon=True)
    worker.start()
    while (event := queue.get()) is not None:
        yield json.dumps(event, ensure_ascii=False) + "\n"
