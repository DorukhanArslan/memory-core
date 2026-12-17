"""Upstream constants of the tool-call replay repair.

Source identifiers and public strings used by the SDK.
"""

from __future__ import annotations

SYNTHETIC_MISSING_TOOL_RESULT_DETAIL_KEY = 'openclawSyntheticMissingToolResult'
DEFAULT_MISSING_TOOL_RESULT_TEXT = (
    "Tool call interrupted before a result was recorded; its outcome is unknown. "
    "Retry only if the operation is read-only or safe to repeat. "
    "If it may have had side effects, verify the current state first instead of repeating it."
)
LEGACY_MISSING_TOOL_RESULT_TEXT = '[openclaw] missing tool result in session history; inserted synthetic error result for transcript repair.'
TOOL_CALL_NAME_MAX_CHARS = 64
TOOL_CALL_NAME_RE = '^[A-Za-z0-9_:.-]+$'
