# Develop and test

Use Python 3.11 or later. Run these commands from the checkout.

```sh
uv sync --frozen
uv run --frozen ruff check .
uv run --frozen python scripts/rename_project.py --check
uv run --frozen pytest -q --ignore=tests/equivalence
uv run --frozen pytest -q tests/equivalence/test_current_target.py
uv run --frozen python scripts/check_distribution.py
```

The distribution check builds the wheel and source archive. It installs each package in a clean environment and tests a consumer outside the checkout.

The **Current OpenClaw memory comparison** workflow also tests interrupted writes, workspace isolation, and secret masking against the pinned release. Download the test results from the workflow artifacts. For a release, run the comparison command with `--full` in place of `--smoke`. The JSON report lists every required suite and case. A missing suite, skipped case, failed assertion or open release behavior keeps the gate closed.

## Publish `memory-remains`

Before publishing a new version, verify that the PyPI trusted publisher matches the current GitHub repository, `publish.yml` and the `pypi` environment. If the repository name changes, update the publisher on PyPI. The published 0.2.0 wheel uses `memory_core`. The checkout supports both `memory_remains` and `memory_core`.

1. Run **Offline package checks** and **Current OpenClaw memory comparison** with `full=true` on the same `main` commit. Package checks use Python 3.11 and 3.12. The 3.12 job retains the tested wheel and source archive.
2. Run both live tests on that commit. Record the commit, model IDs and results. Keep the package hashes and comparison report with the release.
3. Check that the archives are `memory_remains-<version>-py3-none-any.whl` and `memory_remains-<version>.tar.gz`. Run **Publish tested distributions** on the verified commit. Set `package_run` and `comparison_run` to the two successful run IDs from step 1.
4. Compare the PyPI SHA-256 hashes with the tested archives. Install the exact release of `memory-remains` from PyPI in a clean environment and run [the portable example](../examples/portable_memory.py). Tag the verified commit as `v<version>` and publish the release notes.

## Run the console

```sh
python -m pip install ".[demo]"
python -m uvicorn demo.app:app --port 3000
```

Open [the local console](http://127.0.0.1:3000). Enter `/remember Our project review is on Thursday.` and then `/search project review`. Select the citation to see the saved note.

## Check a live conversation

Set `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` and `OPENAI_EMBEDDING_MODEL` for the selected provider. For OpenRouter, use `https://openrouter.ai/api/v1`, `openai/gpt-4.1-mini` and `openai/text-embedding-3-small`.

```sh
MEMORY_REMAINS_LIVE_OPENAI=1 uv run --frozen pytest -q \
  tests/integration/test_langgraph_agent_live.py tests/integration/test_openai_embedding_live.py
```

One agent saves a fact. A fresh agent must find it with its source lines. The embedding test must return the indexed note. [Compatibility](openclaw-2026-12-4.md)
