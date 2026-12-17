"""Compare individual terminal receipts, pagination, restart and retention."""

import json

import pytest

from memory_remains.automation import AutomationJob, FileAutomationStore
from memory_remains.automation_reply import AutomationReply

START = 1_797_033_600_000
INTERVAL = 3600000
OWNER = "agent:main:main"
FIELDS = [
    "action",
    "jobId",
    "sessionKey",
    "runAtMs",
    "ts",
    "durationMs",
    "status",
    "summary",
    "result",
    "error",
    "delivered",
    "deliveryStatus",
    "deliveryError",
    "deliverySuppressionReason",
]
STEPS = [
    {"ok": True, "duration": 11, "delivered": False, "skip": "silent", "summary": None},
    {
        "ok": True,
        "duration": 7,
        "delivered": True,
        "summary": "Gate is open.",
        "result": {"outcome": "progress", "summary": "Gate is open."},
    },
    {"ok": False, "duration": 29, "delivered": False, "summary": "The sensor is unavailable."},
]


def observe(root):
    def open_store():
        return FileAutomationStore(root)

    store = open_store()
    job = AutomationJob(
        "monitor",
        "Monitor",
        "main",
        INTERVAL,
        "",
        anchor_ms=START,
        next_run_at_ms=START,
        session_target="session:" + OWNER,
        agent_turn={"kind": "agentTurn", "message": "Check"},
        options={"sessionKey": OWNER, "delivery": {"mode": "announce"}},
    )
    store.save_jobs([job])
    for index, step in enumerate(STEPS):
        now = START + index * INTERVAL
        claim = store.claim_session_job("main", OWNER, job.id, now)
        assert isinstance(claim, AutomationJob)
        reply = AutomationReply(
            "ok" if step["ok"] else "error", step["summary"], step.get("result"), step.get("skip")
        )
        kwargs = {"ended_at_ms": now + step["duration"], "delivered": step["delivered"]}
        assert store.complete_session_job(claim, reply, **kwargs)
        store = open_store()
        assert not store.complete_session_job(claim, reply, **kwargs)

    def read(**opts):
        return [
            {key: row[key] for key in FIELDS if key in row}
            for row in open_store().list_session_job_runs("main", OWNER, job.id, **opts)
        ]

    assert not store.list_session_job_runs("other", OWNER, job.id)
    assert not store.list_session_job_runs("main", "agent:main:peer", job.id)
    before, page = read(), read(limit=1, offset=1)
    assert [row["durationMs"] for row in before] == [29, 7, 11] and page == before[1:2]
    assert store.maintain_job_history(START + 7 * 86400000 + 10) == 0
    assert store.maintain_job_history(START + 7 * 86400000 + 11) == 1
    return {"before": before, "page": page, "after": read()}


def test_retained_history_after_reopen(tmp_path):
    observed = observe(tmp_path)
    assert observed["after"] == observed["before"][:2]


def test_ordinary_history_against_openclaw(tmp_path, run_openclaw_probe):
    sdk = observe(tmp_path / "sdk")
    (tmp_path / "history.json").write_text(
        json.dumps(
            {
                "start": START,
                "interval": INTERVAL,
                "steps": STEPS,
                "job": "monitor",
                "key": OWNER,
                "fields": FIELDS,
            }
        )
    )
    run_openclaw_probe(
        tmp_path,
        "src/cron",
        "openclaw_job_history.probe.ts",
        JOB_HISTORY_CASE_DIR=str(tmp_path),
        OPENCLAW_STATE_DIR=str(tmp_path / "state"),
    )
    assert sdk == json.loads((tmp_path / "native.json").read_bytes())


def test_history_retention_is_per_job_and_preserves_damaged_data(tmp_path):
    observe(tmp_path)
    store = FileAutomationStore(tmp_path)
    data = json.loads(store.path.read_bytes())
    sample = data["runHistory"][0]
    data["runHistory"] = [{**sample, "runId": f"run-{i}", "ts": START + i} for i in range(2001)]
    data["runHistory"].append({**sample, "jobId": "other"})
    store.path.write_text(json.dumps(data))
    assert store.maintain_job_history(START + 3000) == 1
    retained = json.loads(store.path.read_bytes())["runHistory"]
    assert len(retained) == 2001
    assert not any(row["runId"] == "run-0" for row in retained)
    assert sum(row["jobId"] == "other" for row in retained) == 1
    data["runHistory"] = [{"runId": "damaged"}]
    original = json.dumps(data).encode()
    store.path.write_bytes(original)
    with pytest.raises(ValueError, match="Invalid automation run history"):
        store.maintain_job_history(START)
    assert store.path.read_bytes() == original
