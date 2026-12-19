"""Compare idle admission, active hours and direct cron replies with the pinned Gateway."""

from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime
import json

from memory_remains.automation import AutomationJob, has_running_job
from memory_remains.heartbeat import decide_automation_heartbeat_reply
from memory_remains.heartbeat_policy import within_active_hours
from memory_remains.host.agent_activity import agent_activity, busy

TARGET = "agent:main:main"
SESSIONS = ["agent:other:main", "agent:main:chat:one", "agent:main:chat:two"]
REPLIES = [
    "HEARTBEAT_OK",
    "HEARTBEAT_OK disk full",
    "Server\n  disk full HEARTBEAT_OK.",
    "Disk full\nnotify=false",
    "NO_REPLY",
    "  no_reply  ",
    "NO_REPLY.",
    "NO_R",
    "NO_REPLY\nNO_REPLY",
    "NO_REPLY\nDisk full",
    "Disk full\n\nNO_REPLY",
    "Disk full NO_REPLY",
    "<think>x</think>NO_REPLY",
    "<final>NO_REPLY</final>",
    "",
]
USER_ZONE = "Europe/Istanbul"
DAY = {"start": "09:00", "end": "17:00"}
NIGHT = {"start": "22:00", "end": "02:00", "timezone": "America/New_York"}
WINDOWS = [
    (window, int(datetime.fromisoformat(instant).timestamp() * 1000))
    for window, instant in [
        (DAY, "2026-09-01T05:59:59Z"),
        (DAY, "2026-09-01T06:00:00Z"),
        (DAY, "2026-09-01T14:00:00Z"),
        (NIGHT, "2026-11-01T05:30:00Z"),
        (NIGHT, "2026-11-01T06:30:00Z"),
        (NIGHT, "2026-11-01T07:00:00Z"),
        ({"start": "00:00", "end": "24:00"}, "2026-09-01T20:59:59Z"),
        ({"start": "00:00", "end": "00:00"}, "2026-09-01T20:59:59Z"),
    ]
]


def sdk_policy(root):
    with ExitStack() as stack:
        handles = []
        for key in SESSIONS:
            handle = stack.enter_context(ExitStack())
            handle.enter_context(agent_activity(root, key.split(":")[1], key))
            handles.append(handle)
        sessions = [not busy(root, "main", TARGET, idle_only=True)]
        while handles:
            handles.pop().close()
            sessions.append(not busy(root, "main", TARGET, idle_only=True))

    peer = AutomationJob("peer", "Peer", "main", 60_000, "Check.", running_at_ms=1)
    sibling = replace(peer, id="sibling", agent_id="other")
    queued = replace(peer, running_at_ms=None, queued_at_ms=1)
    waiting = replace(peer, runtime_state={"admissionDeferred": {"reason": "busy"}})
    jobs = [
        not has_running_job([sibling, other], "main", TARGET, idle_only=True)
        for other in (queued, peer, waiting, peer)
    ]
    windows = [
        within_active_hours(replace(peer, options={"activeHours": hours}), instant, USER_ZONE)
        for hours, instant in WINDOWS
    ]
    decisions = map(decide_automation_heartbeat_reply, REPLIES)
    replies = [decision.text if decision.deliver else None for decision in decisions]
    return {"sessions": sessions, "jobs": jobs, "windows": windows, "replies": replies}


def test_heartbeat_admission_policy(tmp_path, run_openclaw_probe):
    data = {"sessions": SESSIONS, "windows": WINDOWS, "userZone": USER_ZONE, "replies": REPLIES}
    (tmp_path / "cases.json").write_text(json.dumps(data))
    run_openclaw_probe(
        tmp_path,
        "src/cron",
        "openclaw_heartbeat_policy.probe.ts",
        HEARTBEAT_POLICY_DIR=str(tmp_path),
    )
    native = json.loads((tmp_path / "native.json").read_bytes())
    assert native["sessions"] == [False, False, True, True]
    assert native["jobs"] == [True, False, True, False]
    assert native["windows"] == [False, True, False, True, True, False, True, False]
    assert sdk_policy(tmp_path) == native
