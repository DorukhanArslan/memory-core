"""Local browser example for the public Python SDK."""

from memory_remains.project_name import DISPLAY_NAME, ENV_PREFIX, LEGACY_PACKAGE_NAME

CONSOLE_TITLE = f"{DISPLAY_NAME} · Memory console"
NOTEBOOK_DIR_ENV = f"{ENV_PREFIX}NOTEBOOK_DIR"
LEGACY_NOTEBOOK_DIR_ENV = f"{LEGACY_PACKAGE_NAME.upper()}_NOTEBOOK_DIR"
