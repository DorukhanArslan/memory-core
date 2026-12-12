"""Compare session replay and workspace memory operations against the pinned release."""
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from equivalence.harness import ROOT, _command, _same_json, _validate_reference
from equivalence.harness import check_sdk
from equivalence.targets.current.coverage import run_release_suites

HERE = Path(__file__).resolve().parent
PIN = json.loads((ROOT / "equivalence/reference.json").read_bytes())
FIXTURE = HERE / "sessions.json"
TOOL_FIXTURE = HERE / "tool-replay.json"
MEMORY_FIXTURE = HERE / "memory.json"
FORGET_REFRESH_FIXTURE = HERE / "forget-refresh.json"
FORGET_REFRESH_PHASES = {
    "refresh": ("forgetBeforeRefresh", "forgetDuringRefresh", "forgetAfterRefresh"),
    "reopen": ("forgetAfterReopen", "forgetAfterRetry"),
}
FORGET_REFRESH_OBSERVATIONS = tuple(name for names in FORGET_REFRESH_PHASES.values() for name in names)
RETRIEVAL_FIXTURE = HERE / "retrieval.json"
RETRIEVAL_OBSERVATIONS = tuple(mode + case for mode in ("vector", "hybrid")
                               for case in ("Semantic", "Mixed", "Tie", "Dated", "Threshold", "Oblique", "Empty", "Reopen"))
SESSION_INDEX_FIXTURE = HERE / "session-index.json"
SESSION_INDEX_OBSERVATIONS = ("sessionIndexPublicationTiming", "sessionIndexAfterQuietPeriod",
                              "sessionIndexWhileClosed", "sessionIndexAfterReopen",
                              "sessionIndexBeforeRestartQuietPeriod", "sessionIndexActiveTurn",
                              "sessionIndexContinuousWrites", "sessionIndexMissedNotification")
REDACTION_FIXTURE = HERE / "provider-redaction.json"
EXPECTED_REDACTION_DIFFERENCES = {"redactionOpenAI", "redactionOpenRouter", "redactionAnthropic", "redactionGoogle"}
REDACTION_ROUTES = tuple(json.loads(REDACTION_FIXTURE.read_bytes())["routes"])
MEMORY_OBSERVATIONS = ("fileDiscovery", "excerpt", "keywordSearch", "citations", "forgetContent",
                       "repair", "promotionRanking", "promotionWrite", "forgetWorkspace")
OBSERVATIONS = ("history", "overlappingReads", "restart", "restartAdmission", "followup", "followupAdmission", "compaction", "compactionAppend",
                "compactionAllowedCompleted", "compactionAllowedPending",
                "compactionRefusedCompleted", "compactionRefusedPending", *MEMORY_OBSERVATIONS, *FORGET_REFRESH_OBSERVATIONS,
                *RETRIEVAL_OBSERVATIONS, *REDACTION_ROUTES, *SESSION_INDEX_OBSERVATIONS)


def verify_package(package, archive):
    lock = gzip.decompress((HERE / "npm-lock.json.gz").read_bytes())
    if hashlib.sha256(lock).hexdigest() != PIN["lockSha256"]:
        raise ValueError("Wrong reference dependency lock")
    actual = json.loads((package.parents[1] / "package-lock.json").read_bytes())
    if actual != json.loads(lock) or actual["packages"]["node_modules/openclaw"]["integrity"] != PIN["npmIntegrity"]:
        raise ValueError("Installed dependency lock differs from the release pin")
    with archive.open("rb") as stream:
        integrity = base64.b64encode(hashlib.file_digest(stream, "sha512").digest()).decode()
    if "sha512-" + integrity != PIN["npmIntegrity"]:
        raise ValueError("Wrong OpenClaw release archive")
    # Workers start in other isolates. Verify their installed code as well as the entry modules.
    with tarfile.open(archive, "r|gz") as tar:
        for item in tar:
            relative = Path(item.name).relative_to("package")
            if item.isfile() and (relative.parts[:1] == ("dist",) or relative == Path("package.json")):
                with (package / relative).open("rb") as installed:
                    expected = hashlib.file_digest(tar.extractfile(item), "sha256").digest()
                    if hashlib.file_digest(installed, "sha256").digest() != expected:
                        raise ValueError(f"Installed module differs from release: {relative}")


def _run_probe(command, cwd, env):
    proc = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=240)
    if proc.returncode:
        raise RuntimeError(f"{Path(command[-1]).name} probe failed: {proc.stdout[-1800:]} {proc.stderr[-1200:]}")


def _run_native_suite(checkout, node, env, suite_dir, probe, *options):
    # Vitest discovers specs beside the pinned source. Each run owns its temporary file.
    with tempfile.NamedTemporaryFile(dir=checkout / suite_dir, prefix="memory-comparison-", suffix=".test.ts") as spec:
        spec.write((HERE / probe).read_bytes())
        spec.flush()
        _run_probe([node, checkout / "node_modules/vitest/vitest.mjs", "run", "--maxWorkers=1", *options, spec.name],
                   checkout, {**env, "CI": "true", "NO_COLOR": "1"})


def _tool_records(messages):
    """Project ordered call/result fields, retaining duplicate rows and synthetic results."""
    records = []
    for message in messages:
        if message["role"] == "assistant":
            records.extend(block for block in message["content"] if block["type"] == "toolCall")
        elif message["role"] == "toolResult":
            records.append({key: message[key] for key in ("role", "toolCallId", "toolName", "isError", "content")})
    return records


def observe_tools(directory, checkout, node, env, *, native):
    fixture = json.loads(TOOL_FIXTURE.read_bytes())
    if native:
        _run_native_suite(checkout, node, {**env, "COMPACTION_FIXTURE": str(TOOL_FIXTURE),
                                          "COMPACTION_RESULTS": str(directory)},
                          "src/agents/embedded-agent-runner", "compaction-tools.probe.ts")
    else:
        _run_probe([sys.executable, "-m", "equivalence.targets.current.compaction_tools", directory, TOOL_FIXTURE],
                   ROOT, env)
    observations, surfaces = {}, {}
    for case in fixture["cases"]:
        result = json.loads((directory / (case + ".json")).read_bytes())
        messages = result.pop("messages")
        outcome = result.pop("outcome")
        if outcome not in {"compacted", "rejected"} or (outcome == "compacted") != isinstance(messages, list):
            raise ValueError("Expected either compaction input or an explicit replay rejection")
        observations[case] = {"outcome": outcome, "toolHistory": _tool_records(messages) if messages is not None else None,
                              "executions": result.pop("executions")}
        if outcome == "rejected":
            observations[case]["reason"] = result.pop("reason")
        surfaces[case] = result
    return observations, surfaces


def observe_memory(directory, checkout, node, env, *, native):
    fixture = json.loads(MEMORY_FIXTURE.read_bytes())
    workspace = directory / "memory-workspace"
    for name, content in fixture["files"].items():
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    if native:
        command = [node, "--import=tsx", HERE / "memory_probe.mjs", directory, MEMORY_FIXTURE]
    else:
        command = [sys.executable, "-m", "equivalence.targets.current.memory_probe", directory, MEMORY_FIXTURE]
    _run_probe(command, checkout if native else ROOT, env)
    rows = json.loads((directory / "memory-results.json").read_bytes())
    if set(rows) != set(MEMORY_OBSERVATIONS):
        raise ValueError("Incomplete workspace memory observations")
    return rows


def observe_forget_refresh(directory, checkout, node, env, *, native):
    state = directory / "forget-refresh"
    state.mkdir()
    rows = {}
    for phase, names in FORGET_REFRESH_PHASES.items():
        if native:
            _run_native_suite(checkout, node, {**env, "FORGET_FIXTURE": str(FORGET_REFRESH_FIXTURE),
                                              "FORGET_RESULTS": str(state), "FORGET_PHASE": phase},
                              "extensions/memory-core/src/memory", "forget-refresh.probe.ts")
        else:
            _run_probe([sys.executable, "-m", "equivalence.targets.current.forget_refresh", phase, state,
                        FORGET_REFRESH_FIXTURE], ROOT, env)
        sample = json.loads((state / f"{phase}.json").read_bytes())
        if set(sample) != set(names):
            raise ValueError(f"Incomplete forget observations during {phase}")
        rows.update(sample)
    fixture = json.loads(FORGET_REFRESH_FIXTURE.read_bytes())
    if rows["forgetBeforeRefresh"] != {key: [fixture[key]["path"]] for key in ("target", "control")}:
        raise ValueError("Both notes must be searchable before the refresh")
    return rows


def observe_provider_redaction(directory, checkout, node, env, *, native):
    phases = ("write", "reopen")
    if native:
        for phase in phases:
            _run_native_suite(checkout, node, {**env, "REDACTION_PHASE": phase, "REDACTION_FIXTURE": str(REDACTION_FIXTURE),
                                              "REDACTION_RESULTS": str(directory)},
                              "src/agents/sessions", "provider-redaction.probe.ts")
    else:
        for phase in phases:
            _run_probe([sys.executable, "-m", "equivalence.targets.current.provider_redaction",
                        phase, directory, REDACTION_FIXTURE], ROOT, env)
    written, reopened = (json.loads((directory / f"redaction-{phase}.json").read_bytes()) for phase in phases)
    if not set(written) == set(reopened) == set(REDACTION_ROUTES):
        raise ValueError("Incomplete provider route observations")
    for name in REDACTION_ROUTES:
        if set(written[name]) != {"live"} or set(reopened[name]) != {"history", "replay"}:
            raise ValueError(f"Missing tool result boundary for {name}")
    return {name: {**written[name], **reopened[name]} for name in REDACTION_ROUTES}


def redaction_sample(*, raw):
    fixture = json.loads(REDACTION_FIXTURE.read_bytes())
    text = fixture["text" if raw else "expectedText"]
    result = {"content": [[{"type": "text", "text": text}]], "rawValuePresent": raw}
    return dict.fromkeys(("live", "history", "replay"), result)


def provider_results_masked(observations):
    masked = redaction_sample(raw=False)
    return all(_same_json(observations[name], masked) for name in REDACTION_ROUTES)


def observation_status(name, native, sdk):
    if _same_json(native, sdk):
        return "matched"
    if (name in EXPECTED_REDACTION_DIFFERENCES and _same_json(native, redaction_sample(raw=True))
            and _same_json(sdk, redaction_sample(raw=False))):
        return "expectedDeviation"
    return "mismatched"


def observe_retrieval(directory, checkout, node, env, *, native):
    if native:
        _run_native_suite(checkout, node, {**env, "RETRIEVAL_FIXTURE": str(RETRIEVAL_FIXTURE),
                                          "RETRIEVAL_RESULTS": str(directory)},
                          "extensions/memory-core/src/memory", "retrieval.probe.ts")
    else:
        _run_probe([sys.executable, "-m", "equivalence.targets.current.retrieval_probe", directory,
                    RETRIEVAL_FIXTURE], ROOT, env)
    rows = json.loads((directory / "retrieval-results.json").read_bytes())
    if set(rows) != set(RETRIEVAL_OBSERVATIONS):
        raise ValueError("Incomplete vector or hybrid search observations")
    return rows


def observe_session_index(directory, checkout, node, env, *, native):
    if native:
        _run_native_suite(checkout, node, {**env, "INDEX_FIXTURE": str(SESSION_INDEX_FIXTURE),
                                          "INDEX_RESULTS": str(directory)},
                          "extensions/memory-core/src/memory", "session-index.probe.ts")
    else:
        _run_probe([sys.executable, "-m", "equivalence.targets.current.session_index", directory, SESSION_INDEX_FIXTURE],
                   ROOT, env)
    rows = json.loads((directory / "session-index-results.json").read_bytes())
    if set(rows) != set(SESSION_INDEX_OBSERVATIONS):
        raise ValueError("Incomplete background session index observations")
    return rows


def observe(directory, checkout, node, package, *, native):
    directory.mkdir()
    env = {
        "HOME": str(directory), "PATH": str(node.parent) + os.pathsep + os.defpath,
        "TZ": "UTC", "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "OPENCLAW_STATE_DIR": str(directory / "state"),
        "OPENCLAW_CONFIG_PATH": str(directory / "config.json"),
    }
    for phase in ("seed", "observe"):
        if native:
            command = [node, "--import=tsx", HERE / "session_probe.mjs", phase, directory, package, FIXTURE]
        else:
            command = [sys.executable, "-m", "equivalence.targets.current.session_probe", phase, directory, FIXTURE]
        _run_probe(command, checkout if native else ROOT, env)
    rows = json.loads((directory / "observe.json").read_bytes())
    tool_rows, surfaces = observe_tools(directory, checkout, node, env, native=native)
    rows.update(tool_rows)
    rows.update(observe_memory(directory, checkout, node, env, native=native))
    rows.update(observe_provider_redaction(directory, checkout, node, env, native=native))
    rows.update(observe_forget_refresh(directory, checkout, node, env, native=native))
    rows.update(observe_retrieval(directory, checkout, node, env, native=native))
    rows.update(observe_session_index(directory, checkout, node, env, native=native))
    if set(rows) != set(OBSERVATIONS):
        raise ValueError("Missing current-target observations")
    return rows, surfaces


def run(checkout, node, package, archive, report, *, smoke):
    reference = _validate_reference(checkout, node, PIN)
    if reference["tree"] != PIN["tree"] or reference["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Unexpected source tree or Node version")
    reference["tagObject"] = _command(["git", "rev-parse", "refs/tags/" + PIN["tag"]], cwd=checkout)
    if reference["tagObject"] != PIN["tagObject"]:
        raise ValueError("Unexpected OpenClaw release tag object")
    verify_package(package, archive)
    sdk = check_sdk()
    with tempfile.TemporaryDirectory(prefix="memory-current-") as tmp:
        native, native_tools = observe(Path(tmp) / "upstream", checkout, node, package, native=True)
        python, sdk_tools = observe(Path(tmp) / "sdk", checkout, node, package, native=False)
    if check_sdk() != sdk:
        raise ValueError("The SDK or comparison code changed during measurement")
    cases = {name: {"status": observation_status(name, native[name], python[name]),
                    "openclaw": native[name], "sdk": python[name]} for name in OBSERVATIONS}
    output = {"mode": "smoke" if smoke else "full", "target": reference, "npmIntegrity": PIN["npmIntegrity"], "sdk": sdk,
              "fixtureSha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
              "memoryFixtureSha256": hashlib.sha256(MEMORY_FIXTURE.read_bytes()).hexdigest(),
              "forgetRefreshFixtureSha256": hashlib.sha256(FORGET_REFRESH_FIXTURE.read_bytes()).hexdigest(),
              "retrievalFixtureSha256": hashlib.sha256(RETRIEVAL_FIXTURE.read_bytes()).hexdigest(),
              "toolFixtureSha256": hashlib.sha256(TOOL_FIXTURE.read_bytes()).hexdigest(),
              "sessionIndexFixtureSha256": hashlib.sha256(SESSION_INDEX_FIXTURE.read_bytes()).hexdigest(),
              "providerRedactionFixtureSha256": hashlib.sha256(REDACTION_FIXTURE.read_bytes()).hexdigest(),
              "providerToolResultsMasked": {"sdk": provider_results_masked(python), "openclaw": provider_results_masked(native)},
              "toolSurfaces": {"openclaw": native_tools, "sdk": sdk_tools},
              "scope": "session history, restart, compaction, workspace files, keyword, vector and hybrid search, citations, forget during refresh, repair, promotion, provider tool redaction and background session indexing", "fullScopePassed": False,
              "observations": cases}
    expected = output["providerToolResultsMasked"]["sdk"] and all(
        row["status"] in {"matched", "expectedDeviation"} for row in cases.values())
    if not smoke:
        output["scope"] = "SDK 0.2.0 Markdown and SQLite host behaviors listed in releaseCoverage.groups"
        output["releaseCoverage"] = run_release_suites(checkout, node)
        if check_sdk() != sdk:
            raise ValueError("The SDK or comparison code changed during release tests")
        output["fullScopePassed"] = expected and output["releaseCoverage"]["passed"]
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(output, indent=2, ensure_ascii=True, allow_nan=False) + "\n")
    print(json.dumps({key: value["status"] for key, value in cases.items()}))
    return 0 if (expected if smoke else output["fullScopePassed"]) else 1
