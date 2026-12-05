"""Verify the two reopened workspaces against the independently retained December records."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from equivalence.get_contract import map_get_fixture_paths
from equivalence.search_contract import _same_json, decode_search_tool_envelope
from equivalence.storage_boundaries import run_workspace_isolation
from equivalence.targets.december_2026.entry_provider import _physical_state
from equivalence.workspace_isolation_evidence import OWNER_FIELDS, validate_workspace_isolation_raw


def _same(observed, expected, message):
    if not _same_json(observed, expected):
        raise ValueError("Workspace isolation: " + message)


def _record(raw, side):
    if isinstance(raw, list) and len(raw) == 1:
        raw = raw[0]
    if not isinstance(raw, dict) or not raw:
        raise ValueError(f"Missing {side} workspace isolation record")
    return raw


def observe_sdk(case, stage):
    directory = stage / case["id"]
    result = run_workspace_isolation(case["input"], openclaw_version="v2026.12.3", evidence_directory=directory)
    raw = _record(json.loads((directory / "python-raw.json").read_bytes()), "SDK")
    if Path(raw["fixtureBase"]).parent != directory.resolve():
        raise ValueError("SDK workspace evidence came from another case directory")
    return result, raw


def _index(owner, now):
    tables = owner["fullSql"]
    required = {"chunks", "memory_core_index_sources", "memory_core_index_sync", "memory_embedding_cache",
                "memory_index_chunk_details", "memory_index_chunk_provenance", "memory_index_chunk_recall_metadata",
                "memory_index_meta"}
    required.update(prefix + suffix for prefix in ("chunks_fts", "paths_fts")
                    for suffix in ("", "_config", "_content", "_data", "_docsize", "_idx"))
    if not required <= tables.keys():
        raise ValueError("SDK capture omits part of the physical index")
    for name, table in tables.items():
        if set(table) != {"columns", "rows"} or not isinstance(table["rows"], list):
            raise ValueError(f"Incomplete SDK SQLite capture of {name}")
        columns = [column["name"] for column in table["columns"]]
        if not columns or len(columns) != len(set(columns)) or any(set(row) != set(columns) for row in table["rows"]):
            raise ValueError(f"SDK SQLite capture lost columns in {name}")
    sync, = tables["memory_core_index_sync"]["rows"]
    _same(sync["workspace"], owner["workspace"], "SQLite publication belongs to another workspace")
    _same(sync["needs_rebuild"], 0, "SDK index is waiting for reconstruction")
    state = _physical_state(lambda name: tables[name]["rows"], native=False)
    files = {row["path"]: row["text"].encode("utf-8") for row in owner["files"]}
    sources = [{"path": r["path"], "source": r["source"]} for r in state["sources"]]
    _same(sources, owner["indexSources"], "index source list differs from SQLite")
    _same(state["paths"], sources, "path search differs from the published sources")
    _same([s["path"] for s in sources], sorted(files), "index differs from the owner's discovered files")
    for source in state["sources"]:
        data = files[source["path"]]
        _same([source["source"], source["size"], source["hash"], source["mtime"]],
              ["memory", len(data), sha256(data).hexdigest(), now], "published source differs from its literal file")

    public = []
    chunks = state["chunks"]
    counts = Counter((r["source"], r["path"]) for r in chunks)
    for source in tables["memory_core_index_sources"]["rows"]:
        _same(source["chunk_count"], counts[source["source"], source["path"]], "stored fragment count differs")
    expected_fts = []
    for chunk in chunks:
        _same([chunk["embedding"], chunk["model"]], [[], "fts-only"], "provider-free SDK index changed")
        _same(chunk["hash"], sha256(chunk["text"].encode()).hexdigest(), "stored fragment hash differs")
        expected_fts.append({k: chunk[k] for k in ("id", "text", "path", "source", "startLine", "endLine", "model")})
        public.append({**{k: chunk[k] for k in ("path", "source", "startLine", "endLine", "text")},
                       **chunk["recall"], "provenance": chunk["provenance"]})
    _same(state["fts"], expected_fts, "keyword table differs from the actual stored fragments")
    public.sort(key=lambda row: tuple(row[k] for k in ("source", "path", "startLine", "endLine", "text")))
    _same(public, owner["published"], "public fragments differ from actual scoped SQLite rows")
    fragments = {(r["path"], r["source"], r["startLine"], r["endLine"], r["text"]) for r in public}
    for query in owner["queries"]:
        for hit in query["candidates"]:
            if (hit["path"], hit["source"], hit["startLine"], hit["endLine"], hit["snippet"]) not in fragments:
                raise ValueError("SDK query returned a fragment outside its actual index")


def _collect_calls(raw, value, roots):
    observations = {}
    for operation, journal in (("queries", "pythonSearchEnvelopes"), ("reads", "pythonGetEnvelopes")):
        calls = [(step["label"], p) for step in value["steps"] for p in step.get(operation, [])]
        for (label, request), original in zip(calls, raw[journal], strict=True):
            _same([original["label"], original["input"]], [label, request], "tool request identity changed")
            result = {"id": request["id"]}
            if operation == "queries":
                result["candidates"] = original["candidates"]
            if "error" in original:
                if operation != "reads" or "envelope" in original:
                    raise ValueError("Ambiguous SDK tool failure record")
                result["error"] = original["error"]
            else:
                result["result"] = decode_search_tool_envelope(original["envelope"])
            observations.setdefault((label, request["agentId"], operation), []).append(result)
    recalls = []
    for row in raw["pythonSearchEnvelopes"]:
        q = row["input"]
        if q.get("recordRecall"):
            recalls.append({"label": row["label"], "agentId": q["agentId"], "workspace": roots[q["agentId"]],
                            "query": q["query"], "results": row["candidates"], "nowMs": value["nowMs"]})
    _same(raw["recallRequests"], recalls, "recall did not use the selected owner's actual candidates")
    return observations


def _validate_sdk(case, result, raw):
    value = case["input"]
    base = Path(raw["fixtureBase"])
    if (not base.is_absolute() or base.parent.name != case["id"]
            or not re.fullmatch(r"sdk-workspace-isolation-[A-Za-z0-9_-]+", base.name)):
        raise ValueError("Invalid SDK workspace evidence root")
    _same([raw["kind"], raw["input"], raw["wallClock"]],
          [value["kind"], value, {"target": "memory_core.index.temporal_decay.datetime.now", "nowMs": value["nowMs"]}],
          "SDK operation, clock or frozen inputs changed")

    shared = raw["sharedConfiguration"]
    relative_db = Path("indexes/custom.sqlite") if value["config"]["sharedConfigStore"] else None
    _same([shared["openclaw_version"], shared["workspace_dir"], shared["store_path"], shared["agent_id"],
           shared["session_search"], shared["search_max_results"], shared["search_min_score"],
           shared["flags"]["vector_search"], shared["flags"]["text_search"]],
          ["v2026.12.3", str(base), str(base / relative_db) if relative_db else None, "main", False, 200, 0, False, True],
          "shared SDK configuration differs from the registered profile")
    subjects = {o["agentId"]: o for o in value["owners"]}
    roots = {agent: str(base / o["workspace"]) for agent, o in subjects.items()}
    opens = [(agent, "initial") for agent in subjects]
    opens.extend((agent, step["label"]) for step in value["steps"] for agent in step.get("reopenAgents", []))
    configs = {}
    for (agent, reason), opened in zip(opens, raw["subjectOpens"], strict=True):
        root = Path(roots[agent])
        index = str(root / (relative_db or ".memory-core/main.sqlite"))
        cfg = {**shared, "workspace_dir": str(root), "store_path": str(root / relative_db) if relative_db else None}
        _same(opened, {"reason": reason, "agentId": agent, "subjectId": subjects[agent]["subjectId"],
                       "workspace": str(root), "config": cfg, "indexDatabasePath": index},
              "SDK subject or reopened handle used another workspace or index")
        configs[agent] = (cfg, index)

    calls = _collect_calls(raw, value, roots)
    files = {agent: {} for agent in subjects}
    ledgers = {}
    writes, removals, checkpoints, steps = [], [], [], []
    for step, cut in zip(value["steps"], raw["snapshots"], strict=True):
        label = step["label"]
        groups = [("initial", value["files"])] if not steps else []
        for write_label, requests in [*groups, (label, step.get("writes", []))]:
            for request in requests:
                agent = request["agentId"]
                writes.append({"label": write_label, "input": request, "selectedWorkspace": roots[agent],
                               "filename": str(Path(roots[agent]) / request["path"])})
                files[agent][request["path"]] = request["text"]
        for request in step.get("removeFiles", []):
            agent = request["agentId"]
            removals.append({"label": label, "input": request, "filename": str(Path(roots[agent]) / request["path"])})
            del files[agent][request["path"]]
        for request in step.get("maintenanceWrites", []):
            agent = request["agentId"]
            checkpoints.append({"label": label, "input": request, "selectedWorkspace": roots[agent]})
            ledgers[agent] = request["state"]

        _same(cut["label"], label, "SDK owner snapshot reordered")
        owners = []
        for agent, owner in zip(subjects, cut["owners"], strict=True):
            cfg, index = configs[agent]
            _same([owner["agentId"], owner["workspace"], owner["config"], owner["indexDatabasePath"]],
                  [agent, roots[agent], cfg, index], "SDK snapshot crossed its owned index")
            _same(owner["files"], [{"path": p, "text": files[agent][p]} for p in sorted(files[agent])],
                  "wrong surviving owner file or content")
            for operation in ("queries", "reads"):
                _same(owner[operation], calls.get((label, agent, operation), []), "SDK transport lost a tool observation")
            _index(owner, value["nowMs"])
            # Physical files are captured as text. Only their parsed JSON is a cross-engine observation.
            stored = {name: json.loads(contents) for name, contents in owner["stateFiles"].items()}
            expected_files = {"memory/.dreams/short-term-recall.json": owner["recallStore"]}
            if agent in ledgers:
                expected_files["memory/.dreams/daily-ingestion.json"] = ledgers[agent]
            _same(stored, expected_files, "workspace recall or maintenance readback differs from its physical files")
            _same(owner["dailyIngestionState"], ledgers.get(agent, {"version": 1, "files": {}}),
                  "maintenance ledger crossed subject ownership")
            owners.append({name: owner[name] for name in OWNER_FIELDS})
        steps.append({"label": label, "owners": owners})
    _same([raw["writes"], raw["removals"], raw["ledgerWrites"]], [writes, removals, checkpoints],
          "recorded SDK file or maintenance operation changed owners")
    public = {"provider": "none", "steps": steps}
    _same(public, raw["result"], "SDK raw public result differs from its independent captures")
    _same(map_get_fixture_paths(public, str(base)), result, "SDK result changed after fixture-path mapping")


def validate_pair(case, native_result, sdk_result, native_raw, sdk_raw):
    try:
        validate_workspace_isolation_raw(case, native_result, [_record(native_raw, "native")])
        _validate_sdk(case, sdk_result, _record(sdk_raw, "SDK"))
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValueError("Incomplete workspace isolation evidence") from error
