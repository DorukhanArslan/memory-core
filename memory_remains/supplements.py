from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, TypedDict

from memory_remains.bootstrap._js import locale_sort_key


class MemoryCorpusResult(TypedDict, total=False):
    corpus: str
    path: str
    title: str
    kind: str
    score: float
    snippet: str
    content: str
    source: str


class MemoryCorpusSupplement(Protocol):
    def search(self, *, query: str, max_results: int, corpus: str) -> list[MemoryCorpusResult]:
        ...

    def get(self, *, path: str, corpus: str) -> MemoryCorpusResult | None:
        ...


@dataclass(frozen=True)
class RegisteredMemoryCorpusSupplement:
    """A host-registered supplement with its real plugin identity.

    Registration lets the corpus coordinator reproduce native plugin-id order
    and failure attribution. Anonymous supplements remain supported separately.
    """

    plugin_id: str
    supplement: MemoryCorpusSupplement
    reader: Callable[..., MemoryCorpusResult | None] | None = None
    searcher: Callable[..., list[MemoryCorpusResult]] | None = None

    def search(self, *, query: str, max_results: int, corpus: str) -> list[MemoryCorpusResult]:
        return self.supplement.search(query=query, max_results=max_results, corpus=corpus)

    def get(self, *, path: str, corpus: str) -> MemoryCorpusResult | None:
        return self.supplement.get(path=path, corpus=corpus)

    def search_native(
        self,
        *,
        query: str,
        max_results: int | None = None,
        agent_id: str | None = None,
        agent_session_key: str | None = None,
        sandboxed: bool | None = None,
    ) -> list[MemoryCorpusResult]:
        """Invoke an explicitly registered search callback with native option omission."""
        if self.searcher is None:
            return self.search(
                query=query, max_results=max_results if max_results is not None else 10, corpus="wiki",
            )
        options = {
            "max_results": max_results, "agent_id": agent_id,
            "agent_session_key": agent_session_key, "sandboxed": sandboxed,
        }
        return self.searcher(query=query, **{
            key: value for key, value in options.items() if value is not None
        })

    def read(
        self,
        *,
        lookup: str,
        from_line: int | None = None,
        line_count: int | None = None,
        agent_id: str | None = None,
        agent_session_key: str | None = None,
        sandboxed: bool | None = None,
    ) -> MemoryCorpusResult | None:
        """Run an explicit excerpt reader, omitting absent native options.

        A registration without a reader retains the legacy provider protocol.
        The provider owns excerpt selection and all fields in its result.
        """
        if self.reader is None:
            return self.get(path=lookup, corpus="wiki")
        options = {
            "from_line": from_line, "line_count": line_count, "agent_id": agent_id,
            "agent_session_key": agent_session_key, "sandboxed": sandboxed,
        }
        return self.reader(lookup=lookup, **{
            key: value for key, value in options.items() if value is not None
        })


@dataclass(frozen=True)
class StaticMemoryCorpusSupplement:
    results: list[MemoryCorpusResult]

    def search(self, *, query: str, max_results: int, corpus: str) -> list[MemoryCorpusResult]:
        del query, corpus
        return sort_corpus_results(self.results)[:max(1, max_results)]

    def get(self, *, path: str, corpus: str) -> MemoryCorpusResult | None:
        del corpus
        for result in self.results:
            if result.get("path") == path:
                return result
        return None


def sort_corpus_results(results: list[MemoryCorpusResult]) -> list[MemoryCorpusResult]:
    """Score descending, then ``localeCompare`` on the path (OpenClaw
    ``extensions/memory-core/src/tools.shared.ts`` ``searchMemoryCorpusSupplements``)."""
    return sorted(
        results,
        key=lambda item: (-float(item.get("score", 0)), locale_sort_key(item.get("path", ""))),
    )
