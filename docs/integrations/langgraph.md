# Connect LangGraph

From the checkout, install the adapter dependencies and the model provider.

```sh
python -m pip install ".[langgraph]" langchain-openai
```

Set `OPENAI_API_KEY` and `OPENAI_MODEL` for your provider. Set `OPENAI_BASE_URL` for a compatible endpoint. Start the [example](../../examples/langgraph_agent.py):

```sh
python examples/langgraph_agent.py --context-window 128000
```

Use the actual context limit of your model. The example keeps the graph checkpoint in memory and saves notes on disk. Use a persistent checkpointer to retain graph state across process restarts.

## Use the graph in an application

Copy `examples/langgraph_agent.py` beside your application module. Choose a separate workspace for each user and a thread ID for each conversation.

```python
import os
from pathlib import Path

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph_agent import AgentContext, build_graph

from memory_remains import FeatureFlags, HostKit, MemoryConfig

root = Path("my-agent-app")
kit = HostKit.open(
    root, config=MemoryConfig(workspace_dir=root, flags=FeatureFlags(vector_search=False))
)
model = ChatOpenAI(model=os.environ["OPENAI_MODEL"], stream_usage=True)
graph = build_graph(
    kit, model, checkpointer=InMemorySaver(), context_window_tokens=128_000
)
config = {"configurable": {"thread_id": "customer-42"}}

for update in graph.stream(
    {"messages": [HumanMessage("Our project codename is velvetkiwi.")]},
    config,
    context=AgentContext(runtime_context="Channel: web chat"),
    stream_mode="updates",
):
    if "maintain" in update:
        print(update["maintain"]["memory_maintenance"])
reply = graph.get_state(config).values["messages"][-1]
```

### Adapter

| Function | Use |
| --- | --- |
| `transcript_rows` | Convert chat messages to transcript rows. |
| `turn_usage` | Read token usage from the assistant message. |
| `has_tool_calls` | Select the tool execution step. |
| `tool_messages` | Build one reply for each tool call. |
| `repair_tool_calls` | Prepare tool history for replay. |
