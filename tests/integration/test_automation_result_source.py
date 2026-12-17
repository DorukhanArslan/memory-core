"""Compare the dispatch decision and result of ordinary automation turns."""

import json

import pytest

from memory_remains.automation import AutomationJob, FileAutomationStore
from memory_remains.automation_reply import resolve_automation_reply

START = 2_000_000_000_000
OWNER = "agent:main:main"

CASES = [
    {"name": "literal-token", "text": "NO_REPLY"},
    {"name": "silent", "text": "NO_REPLY", "meta": {"terminalReply": {"disposition": "silent"}}},
    {
        "name": "failed-progress",
        "text": "Work stopped.",
        "result": {"outcome": "done", "summary": "Premature."},
        "meta": {"error": {"message": "Execution failed."}},
    },
    {"name": "alert", "text": "The queue needs review."},
    {"name": "quiet-record", "text": "Checked the queue.", "result": {"outcome": "no_change"}},
    {
        "name": "progress",
        "text": "The model finished.",
        "result": {"outcome": "progress", "summary": "Checked the queue."},
    },
    {
        "name": "failed-quiet",
        "text": "Checked the queue.",
        "result": {"outcome": "no_change"},
        "meta": {"error": {"message": "Execution failed."}},
    },
    *[
        {
            "name": flag,
            "text": "The check is still running.",
            "result": {"outcome": "no_change"},
            "meta": {flag: value},
        }
        for flag, value in [
            ("yielded", True),
            ("continuationPending", True),
            ("pendingToolCalls", [{"id": "check"}]),
        ]
    ],
]


def settle(root, case):
    store = FileAutomationStore(root)
    prior = {"outcome": "progress", "summary": "Earlier result.", "atMs": START - 10}
    job = AutomationJob(
        "test-job",
        "Test Job",
        "main",
        3_600_000,
        "",
        anchor_ms=START,
        next_run_at_ms=START,
        session_target="session:" + OWNER,
        wake_mode="now",
        agent_turn={"kind": "agentTurn", "message": "test"},
        runtime_state={"lastMeaningfulResult": prior},
        options={"sessionKey": OWNER, "delivery": {"mode": "announce"}},
    )
    store.save_jobs([job])
    claim = store.claim_session_job("main", OWNER, job.id, START)
    assert isinstance(claim, AutomationJob)
    meta = case.get("meta", {})
    kwargs = {
        "text": case["text"],
        "recorded_result": case.get("result"),
        "error": meta.get("error", {}).get("message"),
        "terminal_silent": meta.get("terminalReply", {}).get("disposition") == "silent",
        "pending": bool(
            meta.get("yielded") or meta.get("continuationPending") or meta.get("pendingToolCalls")
        ),
    }
    reply = resolve_automation_reply(**kwargs)
    delivered = reply.skip_delivery is None and reply.status == "ok"
    assert store.complete_session_job(claim, reply, ended_at_ms=START + 10, delivered=delivered)
    assert not FileAutomationStore(root).complete_session_job(claim, reply, ended_at_ms=START + 10)
    (saved,) = FileAutomationStore(root).list_jobs()
    assert saved.runtime_state["lastRunStatus"] == reply.status
    assert saved.runtime_state["lastDelivered"] is delivered
    return {
        "status": reply.status,
        "summary": reply.summary,
        "result": reply.result,
        "skipDelivery": reply.skip_delivery,
        "saved": saved.runtime_state["lastMeaningfulResult"],
        "savedDelivery": saved.runtime_state["lastDeliveryStatus"],
        "deliveryError": saved.runtime_state.get("lastDeliveryError"),
        "suppression": saved.runtime_state.get("deliverySuppressionReason"),
        "runError": saved.runtime_state.get("lastError"),
    }


def test_session_job_dispositions(tmp_path, run_openclaw_probe):
    sdk = {c["name"]: settle(tmp_path / c["name"], c) for c in CASES}
    assert sdk["silent"]["skipDelivery"] == "silent"
    assert sdk["literal-token"]["skipDelivery"] is None
    assert sdk["failed-quiet"]["status"] == "error"
    assert sdk["failed-progress"]["saved"]["summary"] == "Earlier result."
    assert sdk["progress"]["saved"]["summary"] == "Checked the queue."
    assert sdk["yielded"]["result"] is None
    (tmp_path / "cases.json").write_text(
        json.dumps(
            [
                {
                    **c,
                    "start": START,
                    "delivered": c["name"]
                    not in {"silent", "quiet-record", "failed-quiet", "failed-progress"},
                }
                for c in CASES
            ]
        )
    )
    run_openclaw_probe(
        tmp_path,
        "src/cron/isolated-agent",
        "openclaw_automation_result.probe.ts",
        DELIVERY_CASE_DIR=str(tmp_path),
    )
    native = {c["name"]: json.loads((tmp_path / (c["name"] + ".json")).read_bytes()) for c in CASES}
    assert sdk == native


@pytest.mark.parametrize(
    "bad",
    [
        {"outcome": "done"},
        {"outcome": "progress", "summary": "🌿" * 2001},
        {"outcome": "no_change", "summary": ""},
        {"outcome": "progress", "summary": "x", "unknown": 1},
    ],
)
def test_invalid_result_keeps_the_job_claim(tmp_path, bad):
    with pytest.raises(ValueError):
        settle(tmp_path, {"text": "", "result": bad})
    (job,) = FileAutomationStore(tmp_path).list_jobs()
    assert (
        job.running_at_ms == START
        and job.runtime_state["lastMeaningfulResult"]["summary"] == "Earlier result."
    )
