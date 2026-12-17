import ast
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from memory_remains import __version__
from memory_remains.project_name import DIST_NAME, ENV_PREFIX, PACKAGE_NAME, STATE_DIRNAME

ROOT = Path(__file__).resolve().parents[2]


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _project() -> dict:
    return _pyproject()["project"]


def test_distribution_name_and_runtime_identity():
    assert _project()["name"] == DIST_NAME == "memory-remains"
    assert _project()["urls"]["Repository"] == "https://github.com/DorukhanArslan/memory-remains"
    assert (PACKAGE_NAME, ENV_PREFIX, STATE_DIRNAME) == ("memory_remains", "MEMORY_REMAINS_", ".memory-remains")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"python -m pip install {DIST_NAME}=={__version__}" in readme
    assert f"from {PACKAGE_NAME} import " in readme


def _third_party_import_roots() -> set[str]:
    roots: set[str] = set()
    python314_guard = ast.dump(ast.parse("sys.version_info >= (3, 14)", mode="eval").body)
    for source in (ROOT / PACKAGE_NAME).rglob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        # compression is stdlib starting in Python 3.14. On older test
        # interpreters, recognize only imports under its actual version guard.
        future_stdlib = {
            id(node)
            for branch in ast.walk(tree)
            if isinstance(branch, ast.If) and ast.dump(branch.test) == python314_guard
            for statement in branch.body
            for node in ast.walk(statement)
            if isinstance(node, ast.ImportFrom) and node.module == "compression"
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and id(node) not in future_stdlib:
                roots.add(node.module.split(".")[0])
    return roots - set(sys.stdlib_module_names) - {PACKAGE_NAME}


def test_core_dependencies_are_exactly_what_memory_remains_imports():
    names = {re.split(r"[\s<>=!~;\[]", spec, maxsplit=1)[0] for spec in _project()["dependencies"]}

    imports_by_distribution = {
        "bracex": "bracex",
        "httpx": "httpx",
        "icu4py": "icu4py",
        "quickjs-ng": "quickjs",
        "wcmatch": "wcmatch",
        "zstandard": "zstandard",
    }
    assert names == set(imports_by_distribution)
    assert _third_party_import_roots() == set(imports_by_distribution.values())


def test_demo_and_langgraph_are_the_only_extras_and_dev_tools_a_group():
    # The wheel's metadata advertises the demo extra and the langgraph extra (the stack the
    # LangGraph adapter is tested against; the adapter imports none of it). The provider the
    # example uses, pytest and ruff are the PEP 735 dev group, which `uv sync` installs in a
    # checkout.
    extras = _project()["optional-dependencies"]
    groups = _pyproject()["dependency-groups"]

    assert set(extras) == {"demo", "langgraph"}
    assert {spec.split(">=")[0] for spec in extras["demo"]} == {"fastapi", "jinja2", "python-multipart", "uvicorn"}
    assert {spec.split(">=")[0] for spec in extras["langgraph"]} == {"langgraph", "langchain-core"}
    assert set(groups) == {"dev"}
    assert {spec.split(">=")[0] for spec in groups["dev"]} == {
        f"{DIST_NAME}[demo]",
        f"{DIST_NAME}[langgraph]",
        "langchain-openai",
        "pytest",
        "ruff",
        "mypy",
    }


def test_importing_the_langgraph_adapter_loads_no_framework():
    script = (
        "import sys\n"
        "import memory_remains.adapters.langgraph\n"
        "frameworks = {'langchain_core', 'langgraph', 'langchain_openai', 'openai'}\n"
        "loaded = frameworks & set(sys.modules)\n"
        "assert not loaded, loaded\n"
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert completed.returncode == 0, completed.stderr


def test_importing_memory_remains_loads_no_demo_dependency():
    script = (
        "import sys\n"
        "import memory_remains, memory_remains.host\n"
        "loaded = {'fastapi', 'starlette', 'jinja2', 'uvicorn', 'pydantic'} & set(sys.modules)\n"
        "assert not loaded, loaded\n"
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert completed.returncode == 0, completed.stderr


def test_the_adapter_and_the_package_import_in_either_order():
    # The adapter imports the host kit, so no module the kit imports may import the adapter.
    for script in (
        "import memory_remains.adapters.langgraph, memory_remains",
        "import memory_remains, memory_remains.adapters.langgraph",
        "import memory_remains.host, memory_remains.adapters",
    ):
        completed = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
        )

        assert completed.returncode == 0, (script, completed.stderr)
