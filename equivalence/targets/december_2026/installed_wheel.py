"""Verify an installed wheel from outside its checkout under an isolated Python interpreter."""

import argparse
from hashlib import sha256
from importlib import metadata
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
from zipfile import ZipFile

import memory_core
from memory_core.client import Memory
from memory_core.config import MemoryConfig
from memory_core.flags import FeatureFlags
from memory_core.host import HostKit, SessionState


def require(value, message):
    if not value:
        raise ValueError(message)


def check(args):
    checkout, wheel = args.checkout.resolve(), args.wheel.resolve()
    package = Path(memory_core.__file__).resolve().parent
    dist = metadata.distribution("memory-core")
    require(
        sys.flags.isolated
        and sys.prefix != sys.base_prefix
        and package.is_relative_to(Path(sys.prefix).resolve()),
        "Use a fresh virtual environment and python -I",
    )
    require(
        not Path.cwd().resolve().is_relative_to(checkout), "Run the smoke from outside the checkout"
    )
    require(
        not json.loads(dist.read_text("direct_url.json") or "{}")
        .get("dir_info", {})
        .get("editable"),
        "Expected a wheel installation",
    )

    def git(*cmd):
        return subprocess.check_output(["git", "-C", checkout, *cmd])

    commit = git("rev-parse", "HEAD").decode().strip()
    product_tree = git("rev-parse", "HEAD:memory_core").decode().strip()
    require(
        not git("status", "--porcelain", "--", "memory_core", "pyproject.toml", "uv.lock"),
        "Product and packaging sources must match the recorded Git commit",
    )
    source_names = set(git("ls-files", "-z", "--", "memory_core").decode().rstrip("\0").split("\0"))
    with ZipFile(wheel) as archive:
        packaged = {
            name
            for name in archive.namelist()
            if name.startswith("memory_core/") and not name.endswith("/")
        }
        require(
            source_names == packaged, "Installed package file list differs from the source tree"
        )
        for name in sorted(packaged):
            expected = (checkout / name).read_bytes()
            require(
                archive.read(name) == expected == Path(dist.locate_file(name)).read_bytes(),
                "Installed package data differs from the wheel or source: " + name,
            )
    installed = {
        item.metadata["Name"].lower().replace("_", "-"): item.version
        for item in metadata.distributions()
    }
    locked = {
        item["name"]: item.get("version")
        for item in tomllib.loads((checkout / "uv.lock").read_text())["package"]
    }
    require(
        all(v == locked[n] for n, v in installed.items() if n != "memory-core"),
        "Installed dependency differs from uv.lock",
    )
    with tempfile.TemporaryDirectory(prefix="installed-december-") as directory:
        root = Path(directory)
        (root / "memory").mkdir()
        note = root / "memory" / "meeting.md"
        note.write_text("first\nsecond\nthird\n")
        (root / "memory" / "linked.md").symlink_to(note)
        (root / "SOUL.md").write_text("long " * 200)
        config = MemoryConfig(
            workspace_dir=root,
            openclaw_version="v2026.12.3",
            flags=FeatureFlags(vector_search=False),
        )
        memory = Memory.from_workspace(root, config=config, initialize=False, reindex=False)
        found = [file.rel_path for file in memory.workspace.discover_memory_files()]
        require(found == ["memory/meeting.md"], "Public discovery returned unexpected files")
        excerpt = memory.get("memory/meeting.md", from_line=2, lines=1)
        require(
            excerpt["status"] == "ok"
            and excerpt["text"].startswith("second")
            and excerpt["nextFrom"] == 3,
            "Public excerpt lost its continuation",
        )
        host = HostKit(memory, bootstrap_max_chars=120, truncation_warning_mode="off")
        first = host.before_turn(SessionState("agent:main:main", "installed-session"))
        again = host.before_turn(first.session)
        warned = [turn.workspace.prompt_warning.warning_shown for turn in (first, again)]
        logged = [
            any("SOUL.md is" in msg for msg in turn.workspace.warnings) for turn in (first, again)
        ]
        diagnosis = again.workspace.analysis.to_openclaw_report()
        require(
            warned == [True, True] and logged == [True, False], "Prompt and log repetition differ"
        )
        require(
            set(diagnosis)
            == {"truncatedFiles", "nearLimitFiles", "totalNearLimit", "hasTruncation", "totals"},
            "Unexpected December report shape",
        )
        read_def = next(tool for tool in host.tools() if tool["name"] == "memory_get")
        require(
            "An optional corpus outcome of not-registered" in read_def["description"],
            "Old read guidance",
        )
        require(MemoryConfig(root).openclaw_version == "v2026.9.9", "Default release changed")
    return {
        "productCommit": commit,
        "productTree": product_tree,
        "wheel": wheel.name,
        "wheelSha256": sha256(wheel.read_bytes()).hexdigest(),
        "python": sys.version.split()[0],
        "versions": installed,
        "verifiedPackageFiles": len(packaged),
        "found": found,
        "excerpt": excerpt,
        "promptWarnings": warned,
        "fileTruncationLogs": logged,
        "diagnosisFields": sorted(diagnosis),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    print(json.dumps(check(parser.parse_args()), indent=2, sort_keys=True))
