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

| Order | Work | Evidence to keep |
| --- | --- | --- |
| 1 | Finish flush, foreground compaction, and heartbeat migration, scheduling and delivery. | Paired results for each open row in [Flush and heartbeat](openclaw-2026-12-4.md#flush-and-heartbeat). |
| 2 | Compare the remaining Markdown and SQLite behaviors. Resolve differences in session recovery, retrieval, indexing, embeddings, curation and trust. | Inputs, SDK output and tagged OpenClaw output for each [open comparison](openclaw-2026-12-4.md#other-open-comparisons). |
| 3 | Implement or record the release decision for standing intents, automatic recall and optional retrieval modes. | The [release boundaries](openclaw-2026-12-4.md#reference-features-and-release-boundaries) and the full comparison result. |
| 4 | Test one release commit with Python 3.11 and 3.12. Run the live agent and embedding tests and install the wheel and source archive outside the checkout. Check README examples, notices and metadata in both archives. | Release commit, model IDs, test reports and archive hashes. |
| 5 | Publish the tested `memory-core` archives to PyPI. Tag the same commit, publish its release notes and test installation from the index. | Tag, PyPI version and hashes for the installed release. |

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

For publication, configure a PyPI trusted publisher for `DorukhanArslan/memory-core`, workflow `publish.yml`, environment `pypi`. Run **Publish tested distributions** from the release commit on `main`. Supply the successful package and full comparison run IDs for that commit. The workflow uploads the same wheel and source archive that package CI installed.
