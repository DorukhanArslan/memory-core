"""Explicit, user-initiated provider operations. Opening a workspace is always offline."""

import asyncio
import json
import os
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import HTTPException

from memory_core import Memory, MemoryConfig, OpenAICompatibleEmbeddingProvider, TurnUsage
from memory_core.project_name import STATE_DIRNAME


request_key = ContextVar("console_request_key", default=None)
observe = ContextVar("console_turn_observer", default=None)


def notify(kind, **data):
    callback = observe.get()
    if callback:
        callback({"type": kind, **data})


def configured_key(key: str | None = None) -> str | None:
    return key or os.environ.get("OPENAI_API_KEY")


def model_name():
    return os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")


def credentials(key=None):
    key = configured_key(key or request_key.get())
    if not key:
        raise HTTPException(
            409, "Connect a tab key or set OPENAI_API_KEY on the server to use this operation."
        )
    return key, os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")


def check_model_access(key=None):
    key, base = credentials(key)
    model = model_name()
    try:
        response = httpx.get(
            f"{base}/models/{quote(model, safe='')}",
            headers={"Authorization": "Bearer " + key},
            timeout=8,
        )
        if response.status_code in (401, 403):
            raise HTTPException(
                403, "The provider rejected access. Check the key and model permissions."
            )
        if response.status_code == 404:
            raise HTTPException(
                404, "The provider could not find this model or its lookup endpoint."
            )
        response.raise_for_status()
        metadata = response.json()
        if not isinstance(metadata, dict) or not metadata.get("id"):
            raise ValueError("Missing model identifier")
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Could not verify model access with this provider.") from exc
    return {"model": model}


def complete(messages, tools=()):
    key, base = credentials()
    payload = {"model": model_name(), "messages": messages}
    if tools:
        payload["tools"] = [{"type": "function", "function": t} for t in tools]
    try:
        if observe.get():
            return streamed_answer(base, key, payload)
        response = httpx.post(
            base + "/chat/completions",
            json=payload,
            headers={"Authorization": "Bearer " + key},
            timeout=60,
        )
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"], data.get("usage") or {}
    except (httpx.HTTPError, KeyError, ValueError, IndexError) as exc:
        raise HTTPException(502, "The model provider did not return a valid response.") from exc


def streamed_answer(base, key, payload):
    payload.update(stream=True, stream_options={"include_usage": True})
    text, calls, usage = [], {}, {}
    with httpx.stream(
        "POST",
        base + "/chat/completions",
        json=payload,
        headers={"Authorization": "Bearer " + key},
        timeout=60,
    ) as response:
        response.raise_for_status()
        finished = False
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                finished = True
                break
            chunk = json.loads(data)
            usage = chunk.get("usage") or usage
            for choice in chunk.get("choices", []):
                delta = choice.get("delta", {})
                if delta.get("content"):
                    text.append(delta["content"])
                    notify("text", text=delta["content"])
                for part in delta.get("tool_calls", []):
                    call = calls.setdefault(
                        part["index"],
                        {"type": "function", "id": "", "function": {"name": "", "arguments": ""}},
                    )
                    call["id"] += part.get("id") or ""
                    for field in ("name", "arguments"):
                        call["function"][field] += part.get("function", {}).get(field) or ""
                if choice.get("finish_reason"):
                    finished = True
        if not finished:
            raise ValueError("The connection closed before the model finished streaming.")
    answer = {"role": "assistant", "content": "".join(text) or None}
    if calls:
        answer["tool_calls"] = [calls[k] for k in sorted(calls)]
    return answer, usage


def chat_messages(prompt):
    messages = [{"role": "system", "content": prompt["systemPrompt"]}]
    for item in prompt["messages"]:
        role, content = item.get("role"), item.get("content")
        if role == "toolResult":
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": item["toolCallId"],
                    "content": json.dumps(content, ensure_ascii=False),
                }
            )
        elif role in {"user", "assistant"}:
            row = {"role": role, "content": content}
            if isinstance(content, list):
                row["content"] = "\n".join(b["text"] for b in content if b.get("type") == "text")
                calls = [
                    {
                        "id": b["id"],
                        "type": "function",
                        "function": {
                            "name": b["name"],
                            "arguments": json.dumps(b["arguments"], ensure_ascii=False),
                        },
                    }
                    for b in content
                    if b.get("type") == "toolCall"
                ]
                if role == "assistant" and calls:
                    row["tool_calls"] = calls
            if row["content"] or row.get("tool_calls"):
                messages.append(row)
    return messages


def chat_turn(console, text):
    credentials()
    from memory_core import HostModelResult

    receipts = []
    reply = ""

    async def execute(turn):
        nonlocal reply
        if turn.flush_request:
            messages = list(turn.flush_request.messages)
        else:
            prompt = turn.model_request()
            notify("prompt", text=prompt["systemPrompt"])
            messages = chat_messages(prompt)
        for _ in range(8):
            answer, usage = await asyncio.to_thread(complete, messages, turn.tools)
            calls = answer.get("tool_calls") or []
            blocks = [{"type": "text", "text": answer["content"]}] if answer.get("content") else []
            for call in calls:
                fn = call["function"]
                blocks.append(
                    {
                        "type": "toolCall",
                        "name": fn["name"],
                        "id": call["id"],
                        "arguments": json.loads(fn["arguments"]),
                    }
                )
            turn.record_message({"role": "assistant", "content": blocks})
            if not calls:
                if not turn.flush_request:
                    reply = answer.get("content") or ""
                return HostModelResult(
                    TurnUsage(usage.get("prompt_tokens"), usage.get("completion_tokens"))
                )
            messages.append(answer)
            for call in calls:
                fn = call["function"]
                notify("tool_start", name=fn["name"], arguments=json.loads(fn["arguments"]))
                result = await turn.dispatch_async(
                    call["id"], fn["name"], json.loads(fn["arguments"])
                )
                notify(
                    "tool_end",
                    name=fn["name"],
                    arguments=json.loads(fn["arguments"]),
                    result=result,
                )
                receipts.append({"tool": fn["name"], "result": result})
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )
        raise ValueError("The model did not finish within eight steps.")

    outcome = asyncio.run(console.runner().run_turn(text, execute=execute, execute_flush=execute))
    return {
        "reply": reply,
        "calls": receipts,
        "index": outcome.index_status,
        "status": "ok" if outcome.ready else "error",
        "failures": outcome.failures,
    }


async def stream_text(messages):
    key, base = credentials()
    payload = {
        "model": model_name(),
        "messages": messages,
        "stream": True,
    }
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            async with client.stream(
                "POST",
                base + "/chat/completions",
                json=payload,
                headers={"Authorization": "Bearer " + key},
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        return
                    for choice in json.loads(data).get("choices", []):
                        text = choice.get("delta", {}).get("content")
                        if isinstance(text, str):
                            yield text
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise ValueError("The model stream could not finish.") from exc


def hybrid_search(root: Path, query: str):
    key, base = credentials()
    provider = OpenAICompatibleEmbeddingProvider(
        api_key=key,
        base_url=base,
        model=os.environ.get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
    )
    from demo.console import VERSION

    config = MemoryConfig(
        root, store_path=root / STATE_DIRNAME / "hybrid.sqlite", openclaw_version=VERSION
    )
    try:
        return Memory.from_workspace(root, config=config, embedding_provider=provider).search(
            query, corpus="memory"
        )
    except Exception as exc:
        raise HTTPException(502, "The vector index or embedding provider is unavailable.") from exc
