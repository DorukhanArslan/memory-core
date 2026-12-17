from __future__ import annotations


import base64


from dataclasses import asdict


import os


from pathlib import Path


import stat


import time


import traceback


from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


NOW = 2_000_000_000_000


def phase(*operations, agents=None, host=None, custom=False):
    return {"nowMs": NOW, "agents": agents or [{"id": "main", "every": "30m"}],
            "host": host or {"agentIds": ["main"], "retainSource": False},
            "customStore": custom, "ops": [{"op": item} if isinstance(item, str) else item for item in operations]}


def _error_attribute(value, seen, location):
    if isinstance(value, bytes):
        return {"type": "bytes", "base64": base64.b64encode(value).decode()}
    if isinstance(value, BaseException):
        return _error(value, seen, location)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if id(value) in seen:
        return {"type": "reference", "target": seen[id(value)], "constructorName": type(value).__name__}
    seen[id(value)] = location
    if isinstance(value, (tuple, list)):
        return [_error_attribute(item, seen, f"{location}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        return {key: _error_attribute(item, seen, f"{location}.{key}") for key, item in value.items()}
    return {"type": type(value).__name__, "repr": repr(value)}


def _error(error, seen=None, location="$"):
    seen = {} if seen is None else seen
    if id(error) in seen:
        return {"type": "reference", "target": seen[id(error)], "constructorName": type(error).__name__}
    seen[id(error)] = location
    value = {"name": type(error).__name__, "message": str(error), "constructorName": type(error).__name__,
             "ownProperties": {**_error_attribute(vars(error), seen, location + ".ownProperties"),
                               "args": _error_attribute(error.args, seen, location + ".ownProperties.args"),
                               "stack": "".join(traceback.format_exception(error))}}
    for key in ("errno", "filename", "filename2"):
        if getattr(error, key, None) is not None:
            value["ownProperties"][key] = _error_attribute(getattr(error, key), seen, location + ".ownProperties." + key)
    if error.__cause__ is not None:
        value["cause"] = _error(error.__cause__, seen, location + ".cause")
    if error.__context__ is not None:
        value["context"] = _error(error.__context__, seen, location + ".context")
    value["suppressContext"] = error.__suppress_context__
    return value


def _tree(directory):
    directory = Path(directory)
    rows = []
    def entry(current, name):
        try:
            info = current.lstat()
        except OSError as error:
            rows.append({"path": name, "error": _error(error)})
            return
        kind = "symlink" if stat.S_ISLNK(info.st_mode) else "directory" if stat.S_ISDIR(info.st_mode) else "file" if stat.S_ISREG(info.st_mode) else "other"
        row = {"path": name, "mode": stat.S_IMODE(info.st_mode), "kind": kind,
               "physical": {"dev": info.st_dev, "ino": info.st_ino, "nlink": info.st_nlink, "size": info.st_size,
                            "mtimeMs": info.st_mtime_ns / 1_000_000, "ctimeMs": info.st_ctime_ns / 1_000_000}}
        rows.append(row)
        try:
            if kind == "file":
                row["bytes"] = {"type": "bytes", "base64": base64.b64encode(current.read_bytes()).decode()}
            elif kind == "symlink":
                row["target"] = os.readlink(current)
        except OSError as error:
            row["error"] = _error(error)
        if kind == "directory":
            try:
                children = sorted(current.iterdir())
            except OSError as error:
                rows.append({"path": name, "error": _error(error)})
                return
            for child in children:
                entry(child, child.relative_to(directory).as_posix())
    if not directory.exists() and not directory.is_symlink():
        return [{"path": ".", "kind": "absent"}]
    entry(directory, ".")
    return rows


def sdk_doctor_phase(request, *, configured_state=False):
    import memory_remains
    from memory_remains.automation import FileAutomationStore
    from memory_remains.heartbeat_migration import (
        migrate_heartbeat_md, heartbeat_md_migration_findings, heartbeat_migration_archive_dir,
    )
    if not Path(memory_remains.__file__).resolve().is_relative_to(ROOT):
        raise ValueError("Doctor baseline imported a different SDK source tree")
    root, input_value = Path(request["fixtureDirectory"]), request["input"]
    workspace = root / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    store_options = {"store_path": root / "custom-cron" / "jobs.json"} if input_value["customStore"] else {}
    state_options = {"state_dir": root / "state"} if configured_state else {}
    if configured_state and not store_options:
        store_options = {"store_path": root / "state" / "automation.json"}
    store = FileAutomationStore(workspace, **store_options)
    host_options = {"agent_ids": input_value["host"]["agentIds"], "retain_source": input_value["host"]["retainSource"],
                    "monitor_agent_ids": [agent["id"] for agent in input_value["agents"]]}
    state_request = {k: str(v) for k, v in state_options.items()}
    raw = {"fixtureDirectory": str(root), "hostMapping": input_value["host"], "calls": [], "snapshots": [],
           "pid": os.getpid(), "sourceBuildReproduced": False,
           "storeConfiguration": {"root": str(workspace), **{key: str(value) for key, value in store_options.items()}},
           "clock": {"owner": "unittest.mock", "target": "memory_remains.heartbeat_migration.time.time", "nowMs": input_value["nowMs"]}}
    def snapshot():
        monitors = {agent["id"]: value.to_json() if (value := store.read_heartbeat_monitor_scratch(agent["id"])) is not None
                    else {"type": "undefined"} for agent in input_value["agents"]}
        return {"monitors": monitors, "sourceTree": _tree(workspace), "archiveTree": _tree(heartbeat_migration_archive_dir(workspace, **state_options))}
    with patch("memory_remains.heartbeat_migration.time.time", return_value=input_value["nowMs"] / 1000):
        raw["snapshots"].append(snapshot())
        for operation in input_value["ops"]:
            call = {"operation": operation, "clockMs": int(time.time() * 1000)}
            if configured_state:
                call["openclawHome"] = os.environ["OPENCLAW_HOME"]
            raw["calls"].append(call)
            try:
                if operation["op"] == "findings":
                    call["requests"], call["result"] = [], []
                    for agent_id in host_options["agent_ids"]:
                        call["requests"].append({"root": str(workspace), "agent_id": agent_id,
                                                 "store_path": str(store.path), **host_options, **state_request})
                        findings = heartbeat_md_migration_findings(workspace, agent_id=agent_id, store=store,
                                                                   **host_options, **state_options)
                        call["result"].extend(finding.to_json() for finding in findings)
                elif operation["op"] in {"preview", "repair"}:
                    arguments = {**host_options, "now_ms": input_value["nowMs"],
                                 "should_repair": operation["op"] == "repair"}
                    call["request"] = {"root": str(workspace), **arguments, **state_request}
                    returned = migrate_heartbeat_md(workspace, store, **arguments, **state_options)
                    call["result"] = {"changes": list(returned.changes), "warnings": list(returned.warnings)}
                else:
                    if configured_state:
                        owner = store.ensure_heartbeat_monitor(operation["agentId"], generate_job_id=True)
                    else:
                        owner = store.enroll_heartbeat_monitor(operation["agentId"])
                    call["preparation"] = asdict(owner)
                    call["request"] = {"agentId": operation["agentId"], "jobId": owner.job_id,
                                       "content": operation["content"], "nowMs": input_value["nowMs"]}
                    call["result"] = store.write_job_scratch(operation["agentId"], owner.job_id, operation["content"],
                                                             now_ms=input_value["nowMs"]).to_json()
            except Exception as error:
                call["error"] = _error(error)
            call["stateAtReturn"] = {"storePath": str(store.path),
                "bytes": {"type": "bytes", "base64": base64.b64encode(store.path.read_bytes()).decode()} if store.path.exists() else None}
            raw["snapshots"].append(snapshot())
    raw["fixtureTreeAfterClose"] = _tree(root)
    result = {"operations": [{"error": call["error"]} if "error" in call else call["result"] for call in raw["calls"]],
              "snapshots": raw["snapshots"]}
    return {"kind": "heartbeat-doctor-observation", "covers": [], "result": result, "raw": raw}
