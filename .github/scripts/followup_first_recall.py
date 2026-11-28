"""Reopen the four real publication schedules and their measured first responses."""
from pathlib import Path

from equivalence import flush_first_recall as family
from equivalence.flush_execution_bindings import COMPILED_HASHES, prepare_flush_execution_bindings
from equivalence.harness import ROOT, _adapter_identity, _json, _same_json
from equivalence.runtime_oracle import MAX_REJECTED_STREAM_BYTES, MAX_SINGLE_TRACE_BYTES

from followup_flush import digest, provider, raw_capture, record_bytes, require


def verify_process(case, records, directory, public, adapters, release_files):
    trace = records["trace"]
    transport = trace["flushFirstRecallTransport"]
    streams = transport["originalProcessStreams"]
    stdout = record_bytes(directory, "stdout.log", streams["stdout"], MAX_REJECTED_STREAM_BYTES)
    stderr = record_bytes(directory, "stderr.log", streams["stderr"], MAX_REJECTED_STREAM_BYTES)
    require(_same_json(_json(stdout.decode()), {"kind": "official-release-runtime-comparison", "sources": [],
            "results": [{"id": case["id"], "ok": True, "result": public}]}),
            "The first-recall value differs from original OpenClaw stdout")
    require(trace["kind"] == "authenticated-process-thread-trace" and trace["provider"] == "none"
            and trace["networkFetchDenied"] is True, "Missing release execution authority")
    files = transport["rawProcessWorkerTraces"]
    reported = {(item["pid"], item["threadId"]): item["isMainThread"] for item in trace["threads"]}
    require({p.name for p in directory.glob("*.jsonl")} == {item["name"] for item in files}
            and len(files) == len(reported) == trace["protectedWorkerThreads"] + 1,
            "A first-recall worker trace is missing or duplicated")
    seen, release, contexts, fixtures, owners = set(), set(), set(), {}, set()
    for file in files:
        wire = record_bytes(directory, file["name"], file, MAX_SINGLE_TRACE_BYTES)
        require(wire.endswith(b"\n"), "Truncated publication worker trace")
        first, *events = map(_json, wire.decode().splitlines())
        thread = first["pid"], first["threadId"]
        require(thread not in seen and thread in reported and reported[thread] is first["isMainThread"]
                and first["event"] == "bootstrap" and first["preloadSha256"] == adapters["release-preload.mjs"]
                and first["fetchDenied"] is True and first["providerMode"] == "none"
                and file["name"] == f"{thread[0]}-{thread[1]}.jsonl",
                "Worker execution does not belong to this first-recall run")
        seen.add(thread)
        contexts.add(first["contextSha256"])
        for event in events:
            require((event["pid"], event["threadId"]) == thread, "Foreign event in worker trace")
            kind = event["kind"]
            if kind == "release" and event["event"] == "load":
                key = event["package"], event["path"]
                require(release_files.get(key) == event["sha256"], "Release source or worker import changed")
                release.add(key)
                if key[0] == "node_modules/openclaw":
                    owners.add(key[1])
            elif kind == "release" and event["event"] == "resolve-native":
                from equivalence.promotion_apply_bindings import NATIVE_ARTIFACTS

                require(NATIVE_ARTIFACTS.get((event["package"], event["path"])) == event["sha256"],
                        "Unexpected native library in the first-recall run")
            elif kind == "oracle" and event["event"] == "load":
                source = Path(event["path"])
                require(source.parent == ROOT / "equivalence" and event["sha256"] == adapters[source.name],
                        "A different driver participated in the measured flush")
            elif kind == "fixture-capture":
                require(thread[1] == 0 and event["sourcePath"] == str(ROOT / "equivalence/flush-execution.mjs")
                        and event["sha256"] == adapters["flush-execution.mjs"], "Provider fixture changed")
                provider(event, fixtures, directory, adapters)
            else:
                raise ValueError("Unexpected executable event in first-recall worker trace")
    require(len(contexts) == 1 and len({p for p, _ in seen}) == 1 and fixtures
            and seen == set(reported) and len(release) == trace["loadedReleaseFiles"]
            and {"dist/agent-runner-memory-Cc4lCZcs.mjs", "dist/memory-artifact-provenance-DhnyWiV1.mjs",
                 "dist/extensions/memory-core/manager-runtime.js"} <= owners & set(COMPILED_HASHES),
            "Missing authenticated model, append or search owner")
    return {"protectedWorkerThreads": trace["protectedWorkerThreads"], "traceFiles": len(files),
            "fixtureSourceCaptures": len(fixtures),
            "originalStdoutSha256": digest(stdout), "originalStderrSha256": digest(stderr)}


def replay_first_recall(data, cases, args, runtime):
    root = ROOT / ".equivalence-results" / "flush-first-recall"
    require(root.resolve(strict=True) == root, "Noncanonical first-recall evidence root")
    bindings = prepare_flush_execution_bindings(args.reference, Path(runtime["runtimeRoot"]))
    adapters = _adapter_identity()
    require(_same_json(bindings, data["flushExecutionBindings"]) and _same_json(adapters, data["adapterSha256"]),
            "First-recall SDK adapter or native flush owner changed")
    release_files = {(s["package"], s["path"]): s["sha256"] for s in data["followupReleaseSources"]}
    used, results = set(), []
    for case in cases:
        cid = case["id"]
        records = data["followupRows"][cid]
        row = records["case"]
        require(row["referenceMode"] == "authenticated-official-release" and row["runtimeEvidenceValidated"] is True,
                "The retained first-recall case lacks authenticated observations")
        native, sdk = records["native"], records["python"]
        directory, n, nbytes = raw_capture(native, cid, "native", root, used)
        sdk_directory, s, sbytes = raw_capture(sdk, cid, "python", root, used)
        phase = case["input"]["firstRecallPublication"]
        require(row["flushFirstRecallEvidence"] == {"id": cid, "phase": phase,
                "nativeSha256": native["sha256"], "sdkSha256": sdk["sha256"]},
                "Phase proof disagrees with the physically reopened capture")
        require(family.validate_phase(case, row["openclaw"], n[0], "native", evidence_directory=directory) is True
                and family.validate_phase(case, row["python"], s[0], "python", evidence_directory=sdk_directory) is True,
                "Failed to replay the original SQLite, note and first-search observations")
        match = _same_json(row["openclaw"], row["python"])
        require(row["status"] == ("matched" if match else "mismatched"), "First-recall result status changed")
        results.append({
            "id": cid, "validated": True, "publicMatch": match, "phase": phase,
            "nativeRawSha256": native["sha256"], "sdkRawSha256": sdk["sha256"],
            "nativeRawFileBytes": nbytes, "sdkRawFileBytes": sbytes,
            "nativeWitness": n[0]["firstRecallPublication"], "sdkWitness": s[0]["firstRecallPublication"],
            **verify_process(case, records, directory, row["openclaw"], adapters, release_files),
        })
    return results
