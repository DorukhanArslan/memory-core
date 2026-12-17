"""Reject artifacts which could leak checkout files or lose installation metadata."""

from email.message import Message
from zipfile import ZipFile

import pytest

from scripts.check_distribution import inspect_distribution, validate_files, validate_metadata
from memory_remains.project_name import LEGACY_PACKAGE_NAME


NOTICES = {"LICENSE", "LICENSE.openclaw", "LICENSE.unicode", "LICENSE.v8"}
WHEEL_NOTICES = {f"memory_remains-0.2.0.dist-info/licenses/{notice}" for notice in NOTICES}
SHIM = f"{LEGACY_PACKAGE_NAME}/__init__.py"
PACKAGE_FILES = {"memory_remains/__init__.py", "memory_remains/py.typed", SHIM}


def test_wheel_metadata_directory_uses_the_distribution_name(tmp_path):
    wheel = tmp_path / "memory_remains-0.2.0-py3-none-any.whl"
    with ZipFile(wheel, "w") as archive:
        for path in PACKAGE_FILES:
            archive.writestr(path, "")
        for path in ("METADATA", *(f"licenses/{notice}" for notice in NOTICES)):
            archive.writestr(f"wrong_package-0.2.0.dist-info/{path}", "")
    with pytest.raises(ValueError, match="metadata directory"):
        inspect_distribution(wheel, version="0.2.0")


def test_wheel_rejects_private_or_checkout_files():
    valid = {
        *PACKAGE_FILES,
        "memory_remains-0.2.0.dist-info/METADATA",
        *WHEEL_NOTICES,
    }
    validate_files(valid, kind="wheel")
    for forbidden in (".env", "workspace/MEMORY.md", "demo/app.py", "trace/live.jsonl",
                      f"{LEGACY_PACKAGE_NAME}/client.py"):
        with pytest.raises(ValueError, match="Unexpected artifact file"):
            validate_files(valid | {forbidden}, kind="wheel")


def test_artifacts_require_types_and_upstream_notice():
    for kind, valid in (
        ("wheel", {*PACKAGE_FILES, *WHEEL_NOTICES}),
        ("sdist", {*PACKAGE_FILES, *NOTICES,
                   "pyproject.toml", "README.md", "CHANGELOG.md", "PKG-INFO", ".gitignore"}),
    ):
        validate_files(valid, kind=kind)
        for required in (*PACKAGE_FILES, *(p for p in valid if p.rsplit("/", 1)[-1] in NOTICES)):
            with pytest.raises(ValueError, match="Missing artifact file"):
                validate_files(valid - {required}, kind=kind)


def test_metadata_rejects_missing_or_accidental_runtime_dependencies():
    metadata = Message()
    metadata["Name"] = "memory-remains"
    metadata["Version"] = "0.2.0"
    metadata["Requires-Python"] = ">=3.11"
    metadata["License-Expression"] = "MIT AND Unicode-3.0 AND BSD-3-Clause AND SunPro"
    for notice in NOTICES:
        metadata["License-File"] = notice
    metadata["Provides-Extra"] = "demo"
    metadata["Provides-Extra"] = "langgraph"
    metadata["Requires-Dist"] = "httpx>=0.27"
    metadata["Requires-Dist"] = "icu4py==1.2.0"
    metadata["Requires-Dist"] = "quickjs-ng==0.18.0.2"
    metadata["Requires-Dist"] = "wcmatch>=10.1,<11"
    metadata["Requires-Dist"] = "bracex>=3.2.2,<4"
    metadata["Requires-Dist"] = "zstandard>=0.23; python_version < '3.14'"
    metadata["Requires-Dist"] = 'fastapi>=0.115; extra == "demo"'
    metadata["Requires-Dist"] = 'jinja2>=3.1; extra == "demo"'
    metadata["Requires-Dist"] = 'python-multipart>=0.0.20; extra == "demo"'
    metadata["Requires-Dist"] = 'uvicorn>=0.30; extra == "demo"'
    metadata["Requires-Dist"] = 'langgraph>=1.2; extra == "langgraph"'
    metadata["Requires-Dist"] = 'langchain-core>=1.6; extra == "langgraph"'
    validate_metadata(metadata, name="memory-remains", version="0.2.0")
    for requirement in (
        "fastapi>=0.115", 'pytest>=8.3; python_version >= "3.11"',
        'fastapi>=0.115; sys_platform == "win32"',
        'zstandard>=0.23; python_version < "3.15"',
    ):
        bad = Message()
        for key, value in metadata.items():
            bad[key] = value
        bad["Requires-Dist"] = requirement
        with pytest.raises(ValueError, match="dependencies|marker"):
            validate_metadata(bad, name="memory-remains", version="0.2.0")
    del metadata["Requires-Dist"]
    metadata["Requires-Dist"] = "httpx>=0.27"
    with pytest.raises(ValueError, match="dependencies"):
        validate_metadata(metadata, name="memory-remains", version="0.2.0")


def test_metadata_requires_the_requested_version():
    metadata = Message()
    metadata["Name"] = "memory-remains"
    metadata["Version"] = "0.1.0"
    with pytest.raises(ValueError, match="Version"):
        validate_metadata(metadata, name="memory-remains", version="0.2.0")
