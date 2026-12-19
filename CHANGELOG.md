# Changelog

## Unreleased

- Set `dreaming=True` on `SubjectMemory.open()`, `Memory.from_workspace()` or `HostKit.open()` to run Light, REM and Deep in the background. A context manager or `close()` finishes queued work at shutdown.
- Schedule session checks with `HostKit.heartbeat_scheduler()`. By default, checks wait for the agent to be idle. Set `active_hours` to limit when they run.
- Keep pending checks across restarts and record each result in the session job history. Scheduled checks can deliver the same alert again. Return `NO_REPLY` to stay silent.
- Import the SDK as `memory_remains`. The original `memory_core` import still works.
- New workspaces use `.memory-remains`. Existing workspaces keep using `.memory-core` without moving files.
- Use `MEMORY_REMAINS_NOTEBOOK_DIR` for the console. The original `MEMORY_CORE_NOTEBOOK_DIR` setting remains a fallback.

## 0.2.0

Install `memory-remains` and import `memory_core`. Existing workspaces keep their `.memory-core` state directory.

- Save Markdown notes and search a SQLite index by keyword, vector or hybrid score. Results include source lines. Deleting a note during refresh keeps it out of the rebuilt index.
- Reopen session history, recover an interrupted turn and replay compaction checkpoints. A tool call in replay cannot run the tool again.
- Flush daily notes before compaction. Retry a failed or interrupted write without adding the same line twice.
- Schedule ordinary heartbeat jobs, record their outcomes and manage event-conditioned reminders. People who share an agent can list and cancel its reminders. By default, a reminder fires only for its creator.
- Filter project memory by caller and source. Keep registered tool secrets masked across provider requests and reopened history.
- Connect a Python host loop, LangGraph or a streaming application. Python 3.11 and 3.12 are covered by package CI.

[Usage guides](docs/README.md) · [OpenClaw v2026.12.4 comparison](docs/openclaw-2026-12-4.md)
