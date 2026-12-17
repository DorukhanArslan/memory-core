from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from memory_remains.runtime_identity import (
    # Explicit re-export: callers import the compat identity from this module.
    OPENCLAW_COMPAT_RUNTIME_IDENTITY as OPENCLAW_COMPAT_RUNTIME_IDENTITY,
)
from memory_remains.runtime_identity import MEMORY_REMAINS_RUNTIME_IDENTITY, RuntimeIdentity, _read_identities


def strip_runtime_context_custom_messages(
    messages: list[dict[str, Any]],
    *,
    identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
) -> list[dict[str, Any]]:
    if not any(_context_identity(message, identity) for message in messages):
        return messages
    return [
        message
        for message in messages
        if not _context_identity(message, identity)
    ]


def assemble_context_engine_messages(
    messages: list[dict[str, Any]],
    *,
    identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
    append_only_runtime_context: bool = False,
) -> list[dict[str, Any]]:
    """Give the engine a private list while retaining an append-only signed prefix."""
    return list(messages if append_only_runtime_context else
                strip_runtime_context_custom_messages(messages, identity=identity))


def build_context_engine_conversation_snapshot(
    *,
    messages_snapshot: list[dict[str, Any]],
    pre_prompt_message_count: int,
    identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
) -> dict[str, Any]:
    safe_count = max(0, min(pre_prompt_message_count, len(messages_snapshot)))
    pre_prompt_messages = strip_runtime_context_custom_messages(
        messages_snapshot[:safe_count],
        identity=identity,
    )
    turn_messages = strip_runtime_context_custom_messages(
        messages_snapshot[safe_count:],
        identity=identity,
    )
    return {
        "messages": [*pre_prompt_messages, *turn_messages],
        "prePromptMessageCount": len(pre_prompt_messages),
    }


def _context_identity(message: object, identity: RuntimeIdentity) -> RuntimeIdentity | None:
    """Match a persisted custom message to the identity that produced it."""
    if isinstance(message, Mapping) and message.get("role") == "custom":
        for producer in _read_identities(identity):
            if message.get("customType") == producer.runtime_context_custom_type:
                return producer
    return None
