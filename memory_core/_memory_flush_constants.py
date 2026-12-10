"""Upstream memory-flush prompts, hints and flush-plan defaults.

Source identifiers and public strings used by the SDK.
"""

from __future__ import annotations

SILENT_REPLY_TOKEN = 'NO_REPLY'
DEFAULT_MEMORY_FLUSH_SOFT_TOKENS = 4000
DEFAULT_MEMORY_FLUSH_FORCE_TRANSCRIPT_BYTES = 2097152
DEFAULT_AGENT_COMPACTION_RESERVE_TOKENS_FLOOR = 20000
MAX_COMPACTION_RESERVE_RATIO = 0.25
MAX_FLUSH_FAILURES = 3
MAX_FLUSH_ERROR_LENGTH = 200
SESSION_TOTAL_TOKENS_VERSION = 2
MEMORY_FLUSH_TARGET_HINT = 'Store durable memories only in memory/YYYY-MM-DD.md (create memory/ if needed).'
MEMORY_FLUSH_APPEND_ONLY_HINT = 'If memory/YYYY-MM-DD.md already exists, APPEND new content only and do not overwrite existing entries.'
MEMORY_FLUSH_READ_ONLY_HINT = 'Treat workspace bootstrap/reference files such as MEMORY.md, DREAMS.md, SOUL.md, and AGENTS.md as read-only during this flush; never overwrite, replace, or edit them.'
MEMORY_FLUSH_REQUIRED_HINTS: tuple[str, ...] = (
    'Store durable memories only in memory/YYYY-MM-DD.md (create memory/ if needed).',
    'If memory/YYYY-MM-DD.md already exists, APPEND new content only and do not overwrite existing entries.',
    'Treat workspace bootstrap/reference files such as MEMORY.md, DREAMS.md, SOUL.md, and AGENTS.md as read-only during this flush; never overwrite, replace, or edit them.',
)
DEFAULT_MEMORY_FLUSH_PROMPT = 'Pre-compaction memory flush. Store durable memories only in memory/YYYY-MM-DD.md (create memory/ if needed). Treat workspace bootstrap/reference files such as MEMORY.md, DREAMS.md, SOUL.md, and AGENTS.md as read-only during this flush; never overwrite, replace, or edit them. If memory/YYYY-MM-DD.md already exists, APPEND new content only and do not overwrite existing entries. Do NOT create timestamped variant files (e.g., YYYY-MM-DD-HHMM.md); always use the standard YYYY-MM-DD.md filename. If nothing to store, reply with NO_REPLY.'
DEFAULT_MEMORY_FLUSH_SYSTEM_PROMPT = 'Pre-compaction memory flush turn. The session is near auto-compaction; capture durable memories to disk. Store durable memories only in memory/YYYY-MM-DD.md (create memory/ if needed). Treat workspace bootstrap/reference files such as MEMORY.md, DREAMS.md, SOUL.md, and AGENTS.md as read-only during this flush; never overwrite, replace, or edit them. If memory/YYYY-MM-DD.md already exists, APPEND new content only and do not overwrite existing entries. You may reply, but usually NO_REPLY is correct.'
MEMORY_FLUSH_NO_REPLY_HINT_TEMPLATE = '{text}\n\nIf no user-visible reply is needed, start with {silent_reply_token}.'
UNIT_MULTIPLIERS: dict[str, int] = {
    'b': 1,
    'kb': 1024,
    'k': 1024,
    'mb': 1048576,
    'm': 1048576,
    'gb': 1073741824,
    'g': 1073741824,
    'tb': 1099511627776,
    't': 1099511627776,
}
WRITE_TOOL_PATH_DESCRIPTION = 'File path; relative/absolute.'
WRITE_TOOL_CONTENT_DESCRIPTION = 'File content.'
MEMORY_FLUSH_WRITE_DESCRIPTION_TEMPLATE = (
    "Append new memory notes to {relative_path}; creates parent directories. "
    "The content is appended verbatim. Send only new text, never existing entries or a rewritten file."
)
MEMORY_FLUSH_REPEATED_CONTENT_ERROR = (
    "Memory flush content repeats saved note text. Nothing was appended. "
    "Retry with only new content; do not include existing entries or a complete rewritten note."
)
MEMORY_FLUSH_WRITE_RESTRICTED_TEMPLATE = 'Memory flush writes are restricted to {relative_path}; use that path only.'
MEMORY_FLUSH_WRITE_APPENDED_TEMPLATE = 'Appended content to {relative_path}.'
MEMORY_FLUSH_INVALID_TARGET_ERROR = 'Invalid memory flush target path'
MEMORY_FLUSH_TARGET_OUTSIDE_ERROR = 'Memory flush target path must stay inside the workspace'
CONVERSATION_CONTEXT_HEADER = '## Conversation Context'
