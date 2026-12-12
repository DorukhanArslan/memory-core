"""Compare deadline output with no hits, with retained memory, and on immediate retry."""

from dataclasses import replace
import json
from threading import Event

from tests.unit.test_search_deadline_contract import background, call, join, row, setup


def projection(result):
    fields = ("error", "warning", "timedOut", "partial", "timeoutMs", "mode", "unavailable")
    return {**{key: result[key] for key in fields if key in result},
            "hits": [[hit["source"], hit["path"], hit["snippet"]] for hit in result["results"]]}


def test_deadline_and_retry_match_pinned_search(tmp_path, run_openclaw_probe):
    sdk = []
    for partial in (False, True):
        entered, release, finished = Event(), Event(), Event()

        def search(**options):
            if partial:
                options["on_partial_results"]([row(), row("sessions/private", "sessions")])
            entered.set()
            try:
                assert release.wait(5)
                return [row("memory/late.md")]
            finally:
                finished.set()

        cfg, backend, ctx, clock = setup(tmp_path / str(partial), search)
        thread, output = background(lambda: call(cfg, backend, ctx, corpus="memory"))
        try:
            assert entered.wait(5)
            clock.advance(29_999)
            assert thread.is_alive()
            clock.advance(1)
            join(thread)
            timed = projection(output["value"])
        finally:
            release.set()
            if entered.is_set():
                assert finished.wait(5)
        backend.perform = lambda **_: [row("memory/retry.md")]
        retry = projection(call(cfg, backend, ctx, corpus="memory"))
        sdk.append({"timed": timed, "retry": retry})
    assert sdk[0]["timed"]["hits"] == []
    assert sdk[1]["timed"]["hits"] == [["memory", "memory/captured.md", "Captured evidence."]]
    assert all(r["retry"]["hits"][0][1] == "memory/retry.md" for r in sdk)
    run_openclaw_probe(tmp_path, "extensions/memory-core/src", "openclaw_search_deadline.probe.ts",
                      SEARCH_CASE_DIR=str(tmp_path))
    assert sdk == json.loads((tmp_path / "search.json").read_bytes())
    provider = json.loads((tmp_path / "provider.json").read_bytes())
    assert [result["attempts"] for result in provider] == [1, 1, 2, 2, 3]
    assert provider_retries(tmp_path / "provider") == provider


def provider_retries(root):
    attempts = 0

    def search(**_options):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("provider unavailable")
        return [row("memory/recovered.md")]

    config, backend, context, clock = setup(root, search)
    outputs = []

    def observe(cfg, store, ctx):
        result = call(cfg, store, ctx, corpus="memory")
        outputs.append({"error": result.get("error"), "paths": [hit["path"] for hit in result["results"]],
                        "attempts": attempts})

    observe(config, backend, context)
    changed = replace(config, citation_mode="on")
    observe(changed, backend, context)
    other, independent, other_context, _ = setup(root / "other", search, clock=clock)
    other = replace(other, agent_id="other")
    independent.config = other
    observe(other, independent, other_context)
    context = replace(context, clock=lambda: clock.read() + 86_400_000)
    clock.advance(59_999)
    observe(changed, backend, context)
    clock.advance(1)
    observe(changed, backend, context)
    return outputs
