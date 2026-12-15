"""Names available after installation. scripts/rename_project.py checks them against pyproject.toml."""

DIST_NAME = "memory-remains"
PACKAGE_NAME = "memory_core"
DISPLAY_NAME = "memory-core"

# A PyPI rename must preserve workspace paths, stored markers and environment variables.
RUNTIME_SLUG = PACKAGE_NAME.replace("_", "-")
UPPER_NAME = PACKAGE_NAME.upper()
ENV_PREFIX = f"{UPPER_NAME}_"
STATE_DIRNAME = f".{RUNTIME_SLUG}"
