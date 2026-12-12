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

## Publish 0.2.0

1. Run **Offline package checks** and the full **Current OpenClaw memory comparison** on the same `main` commit. Package checks use Python 3.11 and 3.12. The 3.12 job retains the tested wheel and source archive.
2. Run both live tests on that commit. Record the commit, model IDs and results. Keep the package hashes and comparison report with the release.
3. Configure the PyPI trusted publisher for `DorukhanArslan/memory-core`, workflow `publish.yml`, environment `pypi`. Run **Publish tested distributions** on the verified commit. Supply the package and comparison run IDs.
4. Verify the published hashes. Install `memory-core==0.2.0` from PyPI in a clean environment and run the example. Tag the verified commit and publish the release notes.

## Run the console

```sh
python -m pip install ".[demo]"
python -m uvicorn demo.app:app --port 3000
```

Open [the local console](http://127.0.0.1:3000). Enter `/remember Our project review is on Thursday.` and then `/search project review`. Select the citation to see the saved note.

## Check a live conversation

Set `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` and `OPENAI_EMBEDDING_MODEL` for the selected provider. For OpenRouter, use `https://openrouter.ai/api/v1`, `openai/gpt-4.1-mini` and `openai/text-embedding-3-small`.

```sh
MEMORY_CORE_LIVE_OPENAI=1 uv run --frozen pytest -q \
  tests/integration/test_langgraph_agent_live.py tests/integration/test_openai_embedding_live.py
```

One agent saves a fact. A fresh agent must find it with its source lines. The embedding test must return the indexed note. [Compatibility](openclaw-2026-12-4.md)
