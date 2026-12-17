"""Run a workspace's HEARTBEAT.md migration against its selected file store."""

from __future__ import annotations

import argparse
import os
import shlex
import sys
from pathlib import Path

from memory_remains.project_name import PACKAGE_NAME


def repair_command(
    root: Path,
    *,
    store_path: Path,
    state_dir: Path | None,
    agent_ids: tuple[str, ...],
    monitor_agent_ids: tuple[str, ...] | None,
    retain_source: bool,
) -> str:
    """Render a copyable command for the host's absolute workspace and storage paths."""
    argv = [
        sys.executable or "python", "-m", f"{PACKAGE_NAME}.heartbeat_repair",
        str(root), f"--store-path={store_path}",
    ]
    if state_dir is not None:
        argv.append(f"--state-dir={state_dir}")
    for option, agents in (("--agent-id", agent_ids), ("--monitor-agent-id", monitor_agent_ids)):
        if agents is not None:
            # A bare option represents a configured empty list. Omission uses the API default.
            argv.extend([f"{option}={agent}" for agent in agents] or [option])
    if retain_source:
        argv.append("--retain-source")
    if os.name == "nt":
        # PowerShell single-quoted literals also recognize these three typographic quotes.
        quotes = str.maketrans({c: c * 2 for c in "'\u2018\u2019\u201a"})
        return "& " + " ".join("'" + arg.translate(quotes) + "'" for arg in argv)
    return shlex.join(argv)


def main() -> int:
    from memory_remains.automation import FileAutomationStore
    from memory_remains.heartbeat_migration import migrate_heartbeat_md

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("root", type=Path, help="Workspace containing the legacy heartbeat file")
    parser.add_argument("--store-path", type=Path, required=True, help="Workspace's automation store")
    parser.add_argument("--state-dir", type=Path, help="State directory for migration backups")
    parser.add_argument(
        "--agent-id", action="extend", nargs="*", metavar="ID",
        help="Agents that import the note (default: main)",
    )
    parser.add_argument(
        "--monitor-agent-id", action="extend", nargs="*", metavar="ID",
        help="Configured monitors, including disabled ones (default: importing agents)",
    )
    parser.add_argument("--retire", action="store_true", help="Convert one agent's heartbeat to ordinary jobs")
    parser.add_argument("--retain-source", action="store_true", help="Keep the shared legacy file")
    args = parser.parse_args()
    agents = ("main",) if args.agent_id is None else args.agent_id
    if args.retire and (len(agents) != 1 or args.monitor_agent_id is not None):
        parser.error("--retire takes one importing agent; use --retain-source for a shared workspace")
    try:
        store = FileAutomationStore(args.root, store_path=args.store_path)
        if args.retire:
            from memory_remains.heartbeat_retirement import retire_heartbeat

            result = retire_heartbeat(store, agent_id=agents[0], state_dir=args.state_dir, retain_source=args.retain_source)
        else:
            result = migrate_heartbeat_md(
                args.root, store, state_dir=args.state_dir, agent_ids=agents,
                monitor_agent_ids=args.monitor_agent_id, retain_source=args.retain_source,
            )
    except (OSError, ValueError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    for change in result.changes:
        print(change)
    for warning in result.warnings:
        print(warning, file=sys.stderr)
    return int(bool(result.warnings))


if __name__ == "__main__":
    sys.exit(main())
