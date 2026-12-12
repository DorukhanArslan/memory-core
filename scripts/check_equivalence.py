"""Compare Python with pinned OpenClaw source; full acceptance is the default."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from equivalence.targets.current import compare  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-archive", type=Path, required=True,
                        help="Original npm tarball for the selected release.")
    parser.add_argument("--reference", type=Path, required=True,
                        help="Unmodified Git checkout at the exact pinned OpenClaw commit.")
    parser.add_argument("--node", type=Path, required=True, help="Supported Node executable.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--full", action="store_true", help="Run the complete release scope (default).")
    mode.add_argument("--smoke", action="store_true",
                        help="Compare registered cases only; does not establish full equivalence.")
    parser.add_argument("--release-runtime", type=Path, default=ROOT / ".reference/release-runtime",
                        help="Prepared release runtime. For December, provide the installed node_modules/openclaw directory.")
    parser.add_argument("--report", type=Path, required=True, help="Retain every mismatch and coverage gap as JSON.")
    args = parser.parse_args()
    try:
        return compare.run(args.reference.resolve(), args.node.resolve(), args.release_runtime.resolve(),
                           args.release_archive.resolve(), args.report.resolve(), smoke=args.smoke)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"Current comparison could not run: {exc}", file=sys.stderr)
        blocked = {"mode": "smoke" if args.smoke else "full", "target": compare.PIN["tag"],
                   "status": "blocked", "fullScopePassed": False, "error": str(exc)}
        try:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(blocked, indent=2) + "\n", encoding="utf-8")
        except OSError as write_error:
            print(f"Could not write the comparison report: {write_error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
