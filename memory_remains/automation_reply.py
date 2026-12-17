"""Resolve a host's terminal automation output for delivery and job history."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from memory_remains.bootstrap._js import js_trim, truncate_utf16_safe, utf16_len


def _result(value: Mapping[str, object] | None) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("Expected an automation result object")
    outcome = value.get("outcome")
    allowed = ("no_change", "progress", "done", "blocked", "needs_attention")
    if outcome not in allowed or set(value) - {"outcome", "summary"}:
        raise ValueError("Invalid automation result")
    if outcome == "no_change" and "summary" not in value:
        return {"outcome": outcome}
    raw = value.get("summary")
    summary = js_trim(raw) if isinstance(raw, str) else ""
    if not summary or len(summary) > 2000:
        raise ValueError("Automation result summary must have 1 to 2000 characters")
    return {"outcome": outcome, "summary": summary}


@dataclass(frozen=True)
class AutomationReply:
    """The job outcome and the suppression reason to pass to the host's delivery service."""

    status: Literal["ok", "error"]
    summary: str | None
    result: Mapping[str, str] | None
    skip_delivery: Literal["silent", "empty"] | None

    def __post_init__(self):
        normalized = _result(self.result)
        if normalized is not None:
            object.__setattr__(self, "result", MappingProxyType(normalized))


def resolve_automation_reply(
    text: str,
    *,
    recorded_result: Mapping[str, object] | None = None,
    pending: bool = False,
    error: str | None = None,
    terminal_silent: bool = False,
    has_non_text_content: bool = False,
    delivery_requested: bool = True,
) -> AutomationReply:
    """Resolve one agent turn after the host has selected its final payloads."""
    result = _result(recorded_result)
    if pending:
        result = None
    clean = js_trim(text)
    failure = js_trim(error) if error else ""
    if failure:
        clean = f"cron isolated run failed: {failure}"
    summary = truncate_utf16_safe(clean, 2000) + "…" if utf16_len(clean) > 2000 else clean or None
    if failure:
        return AutomationReply("error", summary, result, None)
    if result and result["outcome"] == "no_change":
        return AutomationReply("ok", None, result, "silent")
    skip = None
    if delivery_requested and not has_non_text_content:
        if terminal_silent:
            skip = "silent"
        elif not clean:
            skip = "empty"
    return AutomationReply("ok", result["summary"] if result else summary, result, skip)
