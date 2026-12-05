"""Observe one independent bootstrap input with a fresh process-local warning history."""

import json
import sys

from equivalence.bootstrap_budget import run_bootstrap_budget

if __name__ == "__main__":
    result = run_bootstrap_budget(json.load(sys.stdin), openclaw_version="v2026.12.3")
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
