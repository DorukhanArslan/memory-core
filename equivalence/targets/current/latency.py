"""Measure cited keyword searches and reads from a running Python application."""

import json
import os
import platform
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter_ns

HERE = Path(__file__).resolve()
NOTES, WARMUP, PAIRS, TRIALS = 1000, 10, 100, 5


def ms():
    return perf_counter_ns() / 1e6


def note(i):
    return f"# Project {i:04}\n\nThe project key is silverleaf{i:04}. The API uses port {8000+i}.\n"


def read(peer):
    line = peer.stdout.readline()
    if not line:
        raise RuntimeError("OpenClaw exited before replying")
    return json.loads(line)


def check(i, result, source):
    path = f"memory/project-{i:04}.md"
    citation = f"{path}#L1-L4"
    hit, = result["results"]
    if (result.get("stale") or result.get("provider") != "none"
            or hit["path"] != path or hit["citation"] != citation
            or hit["snippet"] != note(i) + "\nSource: " + citation
            or source["status"] != "ok" or source["path"] != path
            or source["text"] != note(i).rstrip()):
        raise ValueError(f"Unexpected recall for {path}: {result!r} {source!r}")


def open_sdk(root):
    start = ms()
    # The benchmark installs the published 0.2.0 wheel in an isolated environment.
    from memory_core import Memory, __version__

    loaded = ms()
    memory = Memory.from_workspace(root, initialize=False, reindex=False)
    opened = ms()
    memory.store.reindex(memory.workspace)
    return memory, {"load": loaded - start, "open": opened - loaded,
                    "index": ms() - opened, "version": __version__}


def measure(memory, peer, i, sdk_first):
    query, path = f"silverleaf{i:04}", f"memory/project-{i:04}.md"
    row = {"note": i}
    for engine in (("sdk", "node") if sdk_first else ("node", "sdk")):
        responses = []
        for op, args in (("search", {"query": query}), ("get", {"path": path})):
            start = ms()
            if engine == "node":
                print(json.dumps(args), file=peer.stdin, flush=True)
                reply = read(peer)
                elapsed = ms() - start
                row["inside_" + op] = reply["inside"]
                row["bridge_" + op] = elapsed - reply["inside"]
                result = reply["details"]
            else:
                result = (memory.search(query, corpus="memory") if op == "search"
                          else memory.get(path, from_line=1, lines=4))
                elapsed = ms() - start
            row[engine + "_" + op] = elapsed
            responses.append(result)
        check(i, *responses)
    for name in ("sdk", "inside", "node", "bridge"):
        row[name + "_pair"] = row[name + "_search"] + row[name + "_get"]
    return row


def trial(node, package, run, root):
    notes = root / "memory"
    notes.mkdir()
    for i in range(NOTES):
        (notes / f"project-{i:04}.md").write_text(note(i), encoding="utf-8")
    queries = random.Random(run).sample(range(NOTES), 1 + WARMUP + PAIRS)
    # Alternate which implementation first reads the files and which goes first per query.
    if run % 2 == 0:
        memory, python = open_sdk(root)
    start = ms()
    with subprocess.Popen(
        [node, HERE.with_suffix(".mjs"), package / "dist", root],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as peer:
        try:
            js = read(peer)
            js["launch"] = ms() - start - sum(js.values())
            if run % 2:
                memory, python = open_sdk(root)
            rows = [measure(memory, peer, i, (j + run) % 2) for j, i in enumerate(queries)]
            peer.stdin.close()
            if peer.wait(timeout=30):
                raise RuntimeError("OpenClaw did not exit cleanly")
        finally:
            if peer.poll() is None:
                peer.kill()
    return {"sdk": python, "node": js, "first": rows[0], "warm": rows[1 + WARMUP:]}


def main(node, package):
    npm = json.loads((package / "package.json").read_bytes())
    pin = json.loads((HERE.parents[2] / "reference.json").read_bytes())
    if (npm["name"], npm["version"]) != ("openclaw", pin["tag"].removeprefix("v")):
        raise ValueError("Use the pinned OpenClaw npm package")
    runs = []
    for run in range(TRIALS):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PATH": os.environ["PATH"], "HOME": tmp, "TZ": "UTC", "TMPDIR": tmp,
                   "OPENCLAW_STATE_DIR": tmp + "/state", "OPENCLAW_CONFIG_PATH": tmp + "/config.json"}
            out = subprocess.check_output(
                [sys.executable, "-I", HERE, node, package, "--trial", str(run)],
                env=env, cwd=tmp, timeout=150,
            )
            runs.append(json.loads(out))
            print(f"Trial {run + 1} verified", file=sys.stderr, flush=True)
    warm = [row for r in runs for row in r["warm"]]
    medians = {k: median(row[k] for row in warm) for k in warm[0] if k != "note"}
    for name in ("sdk", "node"):
        for phase in runs[0][name]:
            if phase != "version":
                medians[f"{name}_{phase}"] = median(r[name][phase] for r in runs)
    print(json.dumps({"python": platform.python_version(), "platform": platform.platform(),
                      "node": subprocess.check_output([node, "-v"], text=True).strip(),
                      "openclaw": npm["version"], "notes": NOTES, "warmup": WARMUP,
                      "median_ms": medians, "runs": runs}))


if __name__ == "__main__":
    if len(sys.argv) not in (3, 5) or (len(sys.argv) == 5 and sys.argv[3] != "--trial"):
        raise SystemExit("Usage: latency.py NODE OPENCLAW_PACKAGE")
    binary = shutil.which(sys.argv[1])
    if not binary:
        raise SystemExit("Node.js executable not found")
    npm_path = Path(sys.argv[2]).resolve()
    if len(sys.argv) == 3:
        main(Path(binary).resolve(), npm_path)
    else:
        with tempfile.TemporaryDirectory() as directory:
            print(json.dumps(trial(binary, npm_path, int(sys.argv[4]), Path(directory))))
