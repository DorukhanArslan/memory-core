"""Compare Python with pinned OpenClaw source; full acceptance is the default."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from equivalence.harness import _command, run_suite  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("v2026.9.9", "v2026.12.3"),
                        help="Release to measure. An existing September checkout selects the historical target.")
    parser.add_argument("--release-archive", type=Path,
                        help="Original openclaw-2026.12.3.tgz for the December package-byte check.")
    parser.add_argument("--reference", type=Path, required=True,
                        help="Unmodified Git checkout at the exact pinned OpenClaw commit.")
    parser.add_argument("--node", type=Path, required=True, help="Supported Node executable.")
    parser.add_argument("--smoke", action="store_true",
                        help="Compare registered cases only; does not establish full equivalence.")
    parser.add_argument("--heartbeat-scratch-only", action="store_true",
                        help="Run all pinned heartbeat scratch store and migration cases as a focused subset.")
    parser.add_argument("--include-prospective", action="store_true",
                        help="Compatibility option; completed prospective fixtures are now registered by default.")
    parser.add_argument("--dependencies", type=Path, default=ROOT / ".reference/npm",
                        help="Prepared dependencies. For December, provide the npm cache used for the locked install.")
    parser.add_argument("--release-runtime", type=Path, default=ROOT / ".reference/release-runtime",
                        help="Prepared release runtime. For December, provide the installed node_modules/openclaw directory.")
    parser.add_argument("--report", type=Path, required=True, help="Retain every mismatch and coverage gap as JSON.")
    args = parser.parse_args()
    target = args.target
    if target is None:
        december = json.loads((ROOT / "equivalence/targets/december_2026/reference.json").read_text())
        try:
            actual = _command(["git", "rev-parse", "HEAD"], cwd=args.reference)
        except (OSError, RuntimeError):
            actual = None
        target = december["tag"] if actual == december["commit"] or args.release_archive else "v2026.9.9"
    if target == "v2026.12.3":
        from equivalence.targets.december_2026.compare import run

        if args.heartbeat_scratch_only or args.include_prospective or args.smoke:
            parser.error("The December command measures its registered families and reports gaps against all 128.")
        if args.release_archive is None:
            parser.error("Supply --release-archive for the December comparison.")
        try:
            return run(args.reference.resolve(), args.node.resolve(), args.release_runtime.resolve(),
                       args.dependencies.resolve(), args.release_archive.resolve(), args.report.resolve())
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            print(f"December comparison could not be verified: {exc}", file=sys.stderr)
            return 2
    cases = None
    if args.heartbeat_scratch_only:
        from equivalence.heartbeat_scratch_acceptance import build_cases as scratch_cases
        cases = scratch_cases()
    elif args.include_prospective:
        from equivalence.cases import build_cases

        cases = build_cases(include_prospective=True)
    report, code = run_suite(checkout=args.reference.resolve(), node=args.node.resolve(),
                             smoke=args.smoke or args.heartbeat_scratch_only,
                             cases=cases,
                             dependency_root=args.dependencies.resolve(),
                             release_runtime_root=args.release_runtime.resolve())
    try:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        # Original JavaScript strings may contain lone UTF-16 surrogates. JSON
        # escapes retain those exact code units while keeping the file UTF-8.
        args.report.write_text(json.dumps(report, ensure_ascii=True, indent=2, allow_nan=False) + "\n",
                               encoding="utf-8")
    except (OSError, ValueError):
        print("Equivalence report could not be retained.", file=sys.stderr)
        return 2
    print(json.dumps({"mode": report["mode"], "status": report["status"],
                      "summary": report.get("summary", {}), "errors": report["errors"],
                      "mismatchedCaseIds": [row["id"] for row in report.get("cases", [])
                                            if row.get("status") == "mismatched"],
                      "blockedCaseIds": [row["id"] for row in report.get("cases", [])
                                         if row.get("status") == "blocked"],
                      "fullScopePassed": report["fullScopePassed"], "report": str(args.report)}))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
