"""Names available after installation. scripts/rename_project.py checks them against pyproject.toml."""

import stat
from pathlib import Path

DIST_NAME = "memory-remains"
PACKAGE_NAME = "memory_remains"
DISPLAY_NAME = "memory-remains"

# Files and records written by 0.2.0 retain their original names.
LEGACY_PACKAGE_NAME = "memory_core"
LEGACY_SLUG = LEGACY_PACKAGE_NAME.replace("_", "-")

RUNTIME_SLUG = PACKAGE_NAME.replace("_", "-")
UPPER_NAME = PACKAGE_NAME.upper()
ENV_PREFIX = f"{UPPER_NAME}_"
STATE_DIRNAME = f".{RUNTIME_SLUG}"


def workspace_state_dir(root: Path, *, suffix: str = "") -> Path:
    """Keep all state under one directory, including existing deletion records.

    Inspect both names without following links. If both exist, choosing either
    could hide a tombstone, reminder or migration record in the other one.
    """
    current = root / f"{STATE_DIRNAME}{suffix}"
    legacy = root / f".{LEGACY_SLUG}{suffix}"
    selected = None
    for path in (current, legacy):
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode):
            raise ValueError(f"Workspace state must not be a symbolic link: {path}")
        if selected is not None and selected != path:
            raise ValueError(f"Conflicting workspace state paths: {current} and {legacy}")
        selected = path
    return selected or current
