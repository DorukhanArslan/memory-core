"""The LangGraph agent of examples/langgraph_agent.py against a real chat model.

Opt-in: MEMORY_REMAINS_LIVE_OPENAI=1 with OPENAI_API_KEY and OPENAI_MODEL (OPENAI_BASE_URL for an
endpoint other than OpenAI's). memory-remains picks no model, so the test skips without
OPENAI_MODEL. A real model writes a fact in local keyword-search mode. A fresh agent must
retrieve that fact with a memory tool before answering.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

import pytest

from memory_remains import FeatureFlags, HostKit, MemoryConfig, SessionState
from memory_remains.project_name import ENV_PREFIX

LIVE_FLAG = f"{ENV_PREFIX}LIVE_OPENAI"

pytestmark = pytest.mark.skipif(
    os.environ.get(LIVE_FLAG, os.environ.get("MEMORY_CORE_LIVE_OPENAI")) != "1"
    or not os.environ.get("OPENAI_API_KEY")
    or not os.environ.get("OPENAI_MODEL"),
    reason=f"{LIVE_FLAG}=1, OPENAI_API_KEY and OPENAI_MODEL are required for the live agent test",
)


def _say(graph, text: str, config: dict) -> dict:
    from langchain_core.messages import HumanMessage

    return graph.invoke({"messages": [HumanMessage(text)]}, config)


def test_live_langgraph_agent_flushes_and_recalls_from_disk(tmp_path: Path):
    pytest.importorskip("langgraph")
    chat_openai = pytest.importorskip("langchain_openai").ChatOpenAI
    import examples.langgraph_agent as example

    root = tmp_path / "workspace"
    config_memory = MemoryConfig(
        workspace_dir=root, flags=FeatureFlags(vector_search=False)
    )
    kit = HostKit.open(root, config=config_memory)
    model = chat_openai(
        model=os.environ["OPENAI_MODEL"],
        base_url=os.environ.get("OPENAI_BASE_URL") or None,
        stream_usage=True,
        max_tokens=example.DEFAULT_MAX_TOKENS,
    )
    # A small test window makes this short conversation eligible for a real flush.
    graph = example.build_graph(kit, model, context_window_tokens=64)
    config = {"configurable": {"thread_id": "live-thread"}}
    codename = f"orchid-{secrets.token_hex(3)}"

    first = _say(
        graph,
        f"Please remember this durable fact: our project codename is {codename}.",
        config,
    )

    maintenance = first["memory_maintenance"]
    session = SessionState.from_json(first["memory_session"])
    assert first["messages"][-1].type == "ai", "turn 1: no reply"
    assert isinstance(session.entry.get("totalTokens"), int), (
        f"turn 1: no provider usage reached the kit: {maintenance}"
    )
    assert maintenance["flush"] == "token_threshold", f"turn 1: flush not due: {maintenance}"
    assert maintenance["failure"] is None, f"turn 1: flush turn failed: {maintenance}"
    assert session.entry["memoryFlush"] == {"kind": "succeeded", "compactionCount": 0}, (
        f"turn 1: cycle not stamped: {dict(session.entry)}"
    )
    daily = (root / maintenance["target"]).read_text(encoding="utf-8")
    assert codename in daily, f"turn 1: the flush did not write the codename: {daily!r}"

    # A fresh graph has an empty checkpointer. Only the workspace is shared with the writer.
    reader_kit = HostKit.open(root, config=config_memory, flush_config={"enabled": False})
    reader = example.build_graph(reader_kit, model, context_window_tokens=64)
    later = _say(reader, "Use memory_search to look up our project codename. What is it?",
                 {"configurable": {"thread_id": "live-reader"}})
    messages = later["messages"]
    assert messages[-1].type == "ai" and codename.lower() in messages[-1].text.lower()
    for message in messages[:-1]:
        if message.type == "tool" and message.name in {"memory_search", "memory_get"}:
            payload = json.loads(message.content)
            for hit in payload.get("results", [payload]):
                if (hit.get("path") == maintenance["target"] and
                        codename in (hit.get("snippet") or hit.get("text") or "")):
                    return
    pytest.fail("The fresh agent did not retrieve the saved codename from its source note.")
