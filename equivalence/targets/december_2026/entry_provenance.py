"""Replay frozen publication inputs under their literal clocks on real, independent stores."""

import json

from equivalence.entry_provenance_runtime import run_entry_provenance
from equivalence.targets.december_2026 import transcript_sources


def worker_environment(case, home, package):
    value = case["input"]
    if "steps" not in value:
        return transcript_sources.worker_environment(case, home, package)
    clock = home / "entry-clock"
    clock.write_text(str(value["steps"][0]["nowMs"]))
    return {
        **transcript_sources.worker_environment(case, home, package, freeze_date=False),
        "DEC3_ENTRY_CLOCK": str(clock),
    }


def collect_native(case, batch, home, package):
    value = case["input"]
    row, = batch["rows"]
    expected = [step["nowMs"] for step in value["steps"]] if "steps" in value else [value["nowMs"]]
    pids, workers, _ = transcript_sources.collect_workers(batch, home, package)
    required = {
        "openclaw/dist/extensions/memory-core/manager-runtime.js",
        "openclaw/dist/manager-index-metadata-vtMW5hMJ.mjs",
        "openclaw/dist/manager-session-index-preparation-BwP_QHm6.mjs",
    }
    if value["kind"] == "session-projection":
        required.update({"openclaw/dist/session-accessor-BizF2kjr.mjs",
                         "openclaw/dist/session-reset-recall-metadata-Dhgyf4jE.mjs"})
    if len(pids) != 1 or not required.issubset(batch["installed"]):
        raise ValueError("Missing authenticated entry publication owner or worker")
    if "steps" in value:
        for worker in workers:
            clock_file = home / "traces" / f"clock-{worker['threadId']}.jsonl"
            observed = [json.loads(line) for line in clock_file.read_text().splitlines()]
            if (not observed or observed[0] != worker["nowMs"]
                    or observed != [now for now in expected if now in observed]):
                raise ValueError("A worker observed a clock outside the original entry publication schedule")
            worker["literalClocks"] = observed
        if not any(worker["literalClocks"] == expected for worker in workers):
            raise ValueError("No release worker observed the complete sequence of literal clocks")
    elif any(worker["nowMs"] != expected[0] for worker in workers):
        raise ValueError("The provider publication did not start on its original clock")
    row["evidence"]["workers"] = workers


def observe_sdk(case, temporary):
    directory = temporary / case["id"]
    result = run_entry_provenance(case["input"], evidence_directory=directory, openclaw_version="v2026.12.3")
    raw, = json.loads((directory / "python-raw.json").read_bytes())
    return result, raw


def validate_pair(case, public, evidence, sdk_raw):
    if case["input"]["kind"] == "prepared-provider":
        from equivalence.targets.december_2026.entry_provider import validate
    else:
        from equivalence.targets.december_2026.entry_memory import validate
    validate(case, public, evidence, sdk_raw)
