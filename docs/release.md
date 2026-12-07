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

The **Current OpenClaw memory comparison** workflow also tests interrupted writes, workspace isolation, and secret masking against the pinned release. Download the test results from the workflow artifacts.

## Run the console

```sh
python -m pip install ".[demo]"
python -m uvicorn demo.app:app --port 3000
```

Open [the local console](http://127.0.0.1:3000). Enter `/remember Our project review is on Thursday.` and then `/search project review`. Select the citation to see the saved note.

## Check a live conversation

Set `OPENAI_API_KEY` and `OPENAI_MODEL`. Set `OPENAI_BASE_URL` if the endpoint requires it. Run:

```sh
MEMORY_CORE_LIVE_OPENAI=1 uv run --frozen pytest -q tests/integration/test_langgraph_agent_live.py
```

The test asks one agent to save a fact and a fresh agent to retrieve it. For the pinned upstream comparison, see [Compatibility](openclaw-2026-12-4.md).
