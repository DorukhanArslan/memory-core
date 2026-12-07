# Reading memory files with the v2026.12.3 profile

The measurements on this page used `v2026.12.3`. The active comparison targets [v2026.12.4](openclaw-2026-12-4.md). Existing configurations default to `v2026.9.9`.

```python
from pathlib import Path
from memory_core.client import Memory
from memory_core.config import MemoryConfig

root = Path("my-workspace")
config = MemoryConfig(workspace_dir=root, openclaw_version="v2026.12.3")
memory = Memory.from_workspace(root, config=config)
excerpt = memory.get("memory/meeting.md", from_line=2, lines=1)
```

For a note containing three lines, this call returns the second line and a `nextFrom` value of 3. A missing note returns `status="not_found"`. Tool descriptions also help callers interpret optional search sources. For example, a request that includes a wiki can succeed when the workspace has no registered wiki.

| What has been compared | December result |
| --- | --- |
| Finding notes | All 76 discovery cases matched, including the 13 boundary cases for links and file types. |
| Reading excerpts | All 70 cases matched, including invalid line requests, Unicode text limits and continuation hints. |
| Shortening long files at startup | All 77 budget cases matched. A repeated turn includes the model-facing notice each time. The application logs a particular file truncation once per path, content and limit. |
| Creating a new workspace | The December package seeds different content for `AGENTS.md`, `USER.md` and `IDENTITY.md` from the templates frozen in the historical comparison. The startup-budget result covers clipping and reporting. Initial workspace setup has its own open conditions. |
| File read boundaries | Both products matched on 17 static path examples. One required case remains unmeasured for each of the two path-safety conditions. |

The full release record tracks the overall score and the scope of the comparison. [December equivalence tracker](openclaw-2026-12-3-equivalence.md)

## Check an installed wheel

From a clean checkout, build the wheel and install the project’s locked runtime dependencies into a fresh environment. Then run the check from outside the checkout. It verifies the installed package bytes and exercises discovery, the excerpt API and two ordinary host turns. The commands use a POSIX shell with `uv` available.

```sh
source_dir=$(pwd)
run_dir=$(mktemp -d)
uv build --wheel --out-dir "$run_dir/dist"
uv export --frozen --no-dev --no-emit-project --output-file "$run_dir/requirements.txt"
uv venv "$run_dir/venv"
uv pip install --python "$run_dir/venv/bin/python" --require-hashes -r "$run_dir/requirements.txt"
uv pip install --python "$run_dir/venv/bin/python" --no-deps "$run_dir"/dist/*.whl
cd "$run_dir"
"$run_dir/venv/bin/python" -I "$source_dir/equivalence/targets/december_2026/installed_wheel.py" \
  --checkout "$source_dir" --wheel "$run_dir"/dist/*.whl
```
