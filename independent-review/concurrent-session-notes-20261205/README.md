# Concurrent session notes on OpenClaw v2026.11.10

Two chats can end in the same workspace during the same minute. The save needs to preserve both notes and record which chat produced each one. The released OpenClaw hook did this. On SDK commit `73667a1dbba55980e16754444cf3895cc34e85d4`, two trusted saves in flight could leave one note marked untrusted. SDK commit `babb8fd0877d14b611f4b6d950428e240b21cf38` matched the release in the first four cases below. The two model-based naming checks were also replayed against both SDK versions.

This is a separate November release study. The fixed September v2026.9.9 checklist remains at 125/128. The independent-writer case below limits the November conclusion.

| Example | SDK baseline | Candidate | What was read back |
| --- | --- | --- | --- |
| Two untrusted chats ending in the same minute | Match | Match | Both complete Markdown files, names and provenance rows |
| Two trusted chats ending in the same minute | Difference | Match | Both files and the origin, hash, timestamp, session ID and session key attached to each one |
| A note with the chosen name already exists | Match | Match | Original bytes including CRLF, followed by a trusted `/new` note and a tainted `/reset` note under two new names |
| The local calendar day is different from UTC | Match | Match | Los Angeles date, time, filename, Turkish multiline conversation, escaping and provenance |
| Model returns `Recipe / Cards` | Match | Match | Same name `2026-11-18-recipe-cards.md` and 203 bytes |
| Model returns `API request error: insufficient quota` as text | Match | Match | Same fallback name `2026-11-18-1106.md` and 203 bytes |

If another application takes the first name while a save is already in progress, OpenClaw keeps the external note and saves only the second session. The candidate SDK keeps the external note and saves both sessions under suffixes. OpenClaw logged a file-exists error for the first session and gave `-2` to the second. The SDK gave `-2` to the first and `-3` to the second. The originating files and provenance therefore differ in this seventh example. The complete November `sessions.reset-hook.outcomes` condition remains open.

The two model examples use a deterministic OpenAI-compatible HTTP server bound to loopback. OpenClaw submits an actual streamed request through its embedded agent. The SDK's public `HostKit.on_new_session` callback calls the same server. Each side makes one request. The SDK's complete slug instruction occurs inside OpenClaw's user message. The complete provider requests differ because OpenClaw also includes system, clock and runtime context. The retained JSON includes both requests and the resulting notes. The failure profile supplies an error message in a successful provider response.

## What a rerun measures

The release driver loads the keyed agent roster through the published runtime config reader, seeds each previous session through the published session accessor, reads its events back from the real store, dispatches the registered bundled `command:new` or `command:reset` hook and drains pending saves. It reopens the notes and lists provenance through the release's own reader. The two simultaneous saves use separate processes. In a temporary workspace, the driver lets the first process observe that a name is available, then holds its return until the second process reaches the release's lock. The second process's Linux trace confirms the overlap and the exclusive publication under a new name. The full trace digest and the two relevant kernel lines are in the native observation.

The SDK driver uses separate Python processes, actual files and SQLite provenance. It pauses one save after a real name check or a real provenance reservation, starts the second and releases the first. The reader checks the file paths, all bytes and every public provenance field. The expected relationship between session, note contents and owner is checked on each side independently. The older SDK's failure occurs in the second row only.

## Files

- `evidence/observations.zip` holds six original JSON reports. Its `baseline.json` and `candidate.json` contain the four-case results, inputs, both sets of notes and provenance, per-field checks and hashes of the three SDK source files. The four `slug-{baseline,candidate}-{success,error-text}.json` reports contain the paired HTTP requests and physical notes. [Member filenames and original SHA-256 digests](evidence/observations.SHA256SUMS)
- `evidence/native-observations.zip` contains each fixture, its original one-line JSON packet and the physical Markdown notes. Unzip it to replay against either SDK without running the release again. It contains no databases.
- `evidence/external-writer.json`, `evidence/external-native.json` and `evidence/external-native.log.jsonl` preserve the separate writer’s byte and provenance comparison, the original packet and release log.
- `evidence/release.json` identifies the npm archive, upstream source, Node binary, compiled owners, source dependency lock and installed subset used for these observations.
- `SHA256SUMS` covers all evidence and replay code. Run `sha256sum --check SHA256SUMS` from this directory.

To verify the six reports after extracting them, run these commands from this audit directory.

```bash
AUDIT_DIR=$PWD
REPORT_DIR=$(mktemp -d)
unzip -q evidence/observations.zip -d "$REPORT_DIR"
(cd "$REPORT_DIR" && sha256sum --check "$AUDIT_DIR/evidence/observations.SHA256SUMS")
```

## Replay against a chosen SDK checkout

Use Linux x86-64 with Python 3.11 or newer and installed SDK dependencies. The measured toolchain used Python 3.12.14 and Node v24.16.0. A fresh native run also needs strace, the normal Linux native filesystem dependency, and permission to trace its own child process. The original measurements used strace 6.13.

From this audit directory, use an absolute path for `SDK_ROOT` and run the following commands in Bash. Each `--output` directory must be new. The baseline replay exits 1 for its recorded discrepancy and still writes its report. The candidate replay exits 0.

```bash
AUDIT_DIR=$PWD
SDK_ROOT=/absolute/path/to/sdk-checkout
RUN_DIR=$(mktemp -d)
(cd "$SDK_ROOT" && uv sync --frozen --no-dev)
PYTHON="$SDK_ROOT/.venv/bin/python"
unzip -q evidence/native-observations.zip -d "$RUN_DIR/native-observations"
PYTHONPATH="$SDK_ROOT" "$PYTHON" "$AUDIT_DIR/run/scripts/compare_nov10_session_reset.py" \
  --native-observations "$RUN_DIR/native-observations" --output "$RUN_DIR/replay"
```

For a fresh reference, use the official Linux x86-64 Node v24.16.0 binary whose SHA-256 is in `evidence/release.json`. Install the published npm artifact. The ordinary installation below resolves transitive packages as available at install time. The retained measurements instead verified the installed dependencies used by the probes against their release-lock identities. The compact seal records 130 package locations and 17,456 verified files.

```bash
NODE=/absolute/path/to/node-v24.16.0/bin/node
export PATH="$(dirname "$NODE"):$PATH"
npm install --prefix "$RUN_DIR/release" --save-exact openclaw@2026.11.10
RELEASE="$RUN_DIR/release/node_modules/openclaw"
PYTHONPATH="$SDK_ROOT" "$PYTHON" "$AUDIT_DIR/run/scripts/compare_nov10_session_reset.py" \
  --release-root "$RELEASE" --node "$NODE" --output "$RUN_DIR/fresh"
for profile in success error-text; do
  env -i PATH="$PATH" "$NODE" "$AUDIT_DIR/run/scripts/nov10-reset-slug.mjs" \
    "$RELEASE" "$RUN_DIR/slug-$profile" "$PYTHON" "$SDK_ROOT" "$profile"
done
```

To replay the separate application writing an ordinary Markdown file during the save, run the following with the candidate checkout. It exits 1 after recording the difference in `receipt.json`.

```bash
PYTHONPATH="$SDK_ROOT" "$PYTHON" "$AUDIT_DIR/run/scripts/measure_external_writer.py" \
  --release-root "$RELEASE" --node "$NODE" --output "$RUN_DIR/external"
```

The native driver verifies the release build commit and four compiled source hashes before running. The package SHA-256 is `19c923bc781ea06de56888b2a4690967aaa641a4832d1f2112b3f779870cfc30`. Receipt timestamps, process IDs, port numbers and absolute paths may differ on a fresh run.
