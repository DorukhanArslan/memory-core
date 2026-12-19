"""In-process agent activity shared by host sessions and heartbeat workers."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Literal

from memory_remains.session_catalog import _normalize_store_key, normalize_session_agent_id


@dataclass
class _Activity:
    sessions: Counter[str] = field(default_factory=Counter)
    subscribers: dict[object, Callable[[], None]] = field(default_factory=dict)
    waiting: set[str | None] = field(default_factory=set)

    def busy(self, session: str, idle_only: bool) -> bool:
        blocked = bool(self.sessions) if idle_only else bool(self.sessions[session])
        if blocked and self.subscribers:
            self.waiting.add(None if idle_only else session)
        return blocked


_guard = Lock()
_agents: dict[tuple[Path, str], _Activity] = {}


def _scope(root: Path, agent_id: str) -> tuple[Path, str]:
    return Path(root).resolve(), normalize_session_agent_id(agent_id)


def activity_key(agent: str, session_key: str) -> str:
    key = _normalize_store_key(session_key)
    if not key or key.startswith("agent:") or key in {"global", "unknown"}:
        return key
    return f"agent:{agent}:{key}"


def subscribe(root: Path, agent_id: str, wake: Callable[[], None]) -> Callable[[], None]:
    """Wake the worker when a session or the whole agent becomes available."""
    key = _scope(root, agent_id)
    token = object()
    with _guard:
        state = _agents.setdefault(key, _Activity())
        state.subscribers[token] = wake

    def unsubscribe() -> None:
        with _guard:
            if state.subscribers.pop(token, None) is not None and not state.subscribers:
                state.waiting.clear()
                if not state.sessions:
                    del _agents[key]

    return unsubscribe


def busy(root: Path, agent_id: str, session_key: str, *, idle_only: bool) -> bool:
    """Check the target session, or all sessions of this agent for idle-only work."""
    key = _scope(root, agent_id)
    session = activity_key(key[1], session_key)
    with _guard:
        state = _agents.get(key)
        return state is not None and state.busy(session, idle_only)


@contextmanager
def _activity(
    root: Path, agent_id: str, session_key: str, idle_only: bool | None
) -> Iterator[Literal["target", "agent"] | None]:
    key = _scope(root, agent_id)
    session = activity_key(key[1], session_key)
    with _guard:
        state = _agents.setdefault(key, _Activity())
        # Classify contention and reserve the slot in the same critical section.
        # Only the target conversation needs a release notification.
        blocked: Literal["target", "agent"] | None = None
        if idle_only is not None and state.busy(session, False):
            blocked = "target"
        elif idle_only and state.sessions:
            blocked = "agent"
        else:
            state.sessions[session] += 1
    if blocked:
        yield blocked
        return
    try:
        yield None
    finally:
        with _guard:
            state.sessions[session] -= 1
            if not state.sessions[session]:
                del state.sessions[session]
            # A worker must not continuously wake itself after a lost job reservation.
            released = {
                target
                for target in state.waiting
                if (not state.sessions if target is None else target not in state.sessions)
            }
            state.waiting.difference_update(released)
            wakes = tuple(state.subscribers.values()) if released else ()
            if not state.sessions and not state.subscribers:
                del _agents[key]
        for wake in wakes:
            wake()


@contextmanager
def agent_activity(root: Path, agent_id: str, session_key: str) -> Iterator[None]:
    """Count foreground work, including queued turns, until it physically settles."""
    with _activity(root, agent_id, session_key, None):
        yield


def admit(root: Path, agent_id: str, session_key: str, *, idle_only: bool):
    """Yield the blocker, or None with the background turn reserved."""
    return _activity(root, agent_id, session_key, idle_only)
