"""Plain text from OpenClaw v2026.12.4 terminal preparation and direct cron delivery."""

import pytest

from memory_remains.heartbeat import (
    HeartbeatReplyDecision,
    decide_automation_heartbeat_reply,
    decide_heartbeat_reply,
)


@pytest.mark.parametrize(
    "text",
    [
        "HEARTBEAT_OK",
        "HEARTBEAT_OK disk full",
        "Server\n  disk full HEARTBEAT_OK.",
        "    disk full\n    check logs",
        "Disk full\nnotify=false",
        "NO_R",
        "NO_REPLY.",
        "Disk full NO_REPLY",
    ],
)
def test_direct_cron_preserves_visible_text(text):
    assert decide_automation_heartbeat_reply(text) == HeartbeatReplyDecision(
        True, text, None, False
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Disk full\n\nNO_REPLY", "Disk full"),
        ("NO_REPLY\nDisk full", "Disk full"),
        ("NO_REPLY\nNO_REPLY", "NO_REPLY"),
        ("<final>NO_REPLY\nUpdate</final>", "Update"),
    ],
)
def test_terminal_control_line_is_removed_only_once(text, expected):
    assert decide_automation_heartbeat_reply(text).text == expected


@pytest.mark.parametrize(
    "text", ["NO_REPLY", "  no_reply  ", "<think>x</think>NO_REPLY", "<final>NO_REPLY</final>"]
)
def test_terminal_silence_is_not_announced(text):
    assert decide_automation_heartbeat_reply(text) == HeartbeatReplyDecision(
        False, "", "ok-token", False
    )


def test_empty_reply_and_legacy_acknowledgement():
    assert decide_automation_heartbeat_reply(None).event_status == "ok-empty"
    assert decide_heartbeat_reply("HEARTBEAT_OK disk full").event_status == "ok-token"
