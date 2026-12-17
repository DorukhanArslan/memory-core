"""Identity and comparison checks for the pinned upstream release."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_SHA = re.compile(r"[0-9a-f]{40}\Z")


class HarnessError(RuntimeError):
    """A fixed, credential-free diagnostic for unavailable comparison evidence."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.rejected_evidence: dict | None = None


def _json(raw: str) -> Any:
    def invalid_constant(_: str) -> None:
        raise ValueError("non-finite JSON constant")

    return json.loads(raw, parse_constant=invalid_constant)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load(path: Path) -> Any:
    try:
        return _json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        raise HarnessError("manifest-unavailable", "A required suite manifest is missing or invalid.") from None


def _command(args: list[str], *, cwd: Path | None = None) -> str:
    try:
        result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise HarnessError("preflight-failed", "A required preflight command could not complete.") from None
    if result.returncode != 0:
        raise HarnessError("preflight-failed", "A required preflight command failed.")
    return result.stdout.strip()


def _version(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", value)
    if match is None:
        raise HarnessError("node-unsupported", "Node did not report a supported release version.")
    return tuple(int(part) for part in match.groups())


def _supports_node(version: str, ranges: str) -> bool:
    """Evaluate the simple comparator ranges in the pinned release contract."""
    parsed = _version(version)
    for alternative in ranges.split("||"):
        comparisons = re.findall(r"(>=|<=|>|<|=)?\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?", alternative)
        residue = re.sub(r"(>=|<=|>|<|=)?\s*\d+(?:\.\d+)?(?:\.\d+)?", "", alternative)
        if not comparisons or residue.strip():
            raise HarnessError("node-range-invalid", "The reference Node range is not supported by this gate.")
        accepted = True
        for operator, major, minor, patch in comparisons:
            bound = (int(major), int(minor or 0), int(patch or 0))
            checks = {">=": parsed >= bound, ">": parsed > bound, "<=": parsed <= bound,
                      "<": parsed < bound, "=": parsed == bound, "": parsed == bound}
            accepted = accepted and checks[operator]
        if accepted:
            return True
    return False


def _validate_reference(checkout: Path, node: Path, target: dict[str, Any]) -> dict[str, Any]:
    commit, tag = target.get("commit"), target.get("tag")
    if (not isinstance(commit, str) or not _SHA.fullmatch(commit)
            or not isinstance(tag, str) or not re.fullmatch(r"v\d+\.\d+\.\d+", tag)):
        raise HarnessError("reference-contract-invalid", "The suite requires an exact release and Git commit.")
    if not checkout.is_dir() or not (checkout / ".git").exists():
        raise HarnessError("reference-missing", "An actual pinned OpenClaw Git checkout is required.")
    actual = _command(["git", "rev-parse", "HEAD"], cwd=checkout)
    if actual != commit:
        raise HarnessError("reference-commit-mismatch", "The reference checkout is at the wrong Git commit.")
    top = Path(_command(["git", "rev-parse", "--show-toplevel"], cwd=checkout)).resolve()
    if top != checkout.resolve():
        raise HarnessError("reference-root-mismatch", "The reference path must identify the checkout root.")
    if _command(["git", "status", "--porcelain", "--untracked-files=no"], cwd=checkout):
        raise HarnessError("reference-dirty", "The reference checkout has modified tracked files.")
    package = _load(checkout / "package.json")
    if not isinstance(package, dict) or package.get("version") != tag.removeprefix("v"):
        raise HarnessError("reference-version-mismatch", "The reference package version differs from the release contract.")
    if not node.is_file() or not os.access(node, os.X_OK):
        raise HarnessError("node-missing", "An executable Node binary is required.")
    actual_node = _command([str(node), "--version"])
    ranges = target.get("nodeRanges")
    if isinstance(ranges, list):
        ranges = " || ".join(ranges)
    if not isinstance(ranges, str) or not _supports_node(actual_node, ranges):
        raise HarnessError("node-unsupported", "Node is outside the pinned release's supported range.")
    minimum = target.get("nodeMin")
    if not isinstance(minimum, str) or _version(actual_node) < _version(minimum):
        raise HarnessError("node-unsupported", "Node is below the suite's minimum supported version.")
    package_ranges = package.get("engines", {}).get("node")
    if not isinstance(package_ranges, str) or not _supports_node(actual_node, package_ranges):
        raise HarnessError("node-unsupported", "Node is outside the reference package's supported range.")
    return {"tag": tag, "commit": actual, "tree": _command(["git", "rev-parse", "HEAD^{tree}"], cwd=checkout),
            "nodeVersion": actual_node, "packageVersion": package["version"],
            "packageSha256": _digest(checkout / "package.json")}


def _same_json(left: Any, right: Any) -> bool:
    # bool is a subclass of int in Python; JSON booleans must not pass as 1/0.
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same_json(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_same_json(a, b) for a, b in zip(left, right))
    return left == right


def git(cwd: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", cwd, *args], text=True).strip()


def check_sdk() -> dict:
    if git(ROOT, "status", "--porcelain", "--untracked-files=all", "--", "memory_remains", "equivalence", "scripts/check_equivalence.py"):
        raise ValueError("Commit the SDK and comparison sources before scoring.")
    return {
        "commit": git(ROOT, "rev-parse", "HEAD"),
        "tree": git(ROOT, "rev-parse", "HEAD:memory_remains"),
        "comparisonTree": git(ROOT, "rev-parse", "HEAD:equivalence"),
    }
