"""Compare deadline output with no hits, with retained memory, and on immediate retry."""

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
