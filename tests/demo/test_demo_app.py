"""The browser's forms operate on the installed SDK's real workspace and index."""

import json

import pytest

from fastapi.testclient import TestClient

from demo.app import create_app


def test_notebook_lifecycle_and_workspace_isolation(tmp_path):
    def submit(client, action, text="", original=""):
        return client.post(
            "/notes",
            data={"book": "personal", "action": action, "text": text, "original": original},
        )

    client = TestClient(create_app(tmp_path))
    assert submit(client, "add", "I like black coffee.").status_code == 200
    assert submit(client, "add", "I like black coffee.").status_code == 409
    client = TestClient(create_app(tmp_path))
    hit = client.get("/", params={"q": "coffee"})
    assert "MEMORY.md · Lines" in hit.text and "<code>- I like black coffee.</code>" in hit.text
    other = client.get("/", params={"q": "coffee", "book": "work"})
    assert (
        "No matching notes" in other.text
        and "<code>- I like black coffee.</code>" not in other.text
    )
    assert submit(client, "replace", "I like green tea.", "I like black coffee.").status_code == 200
    assert submit(client, "remove", original="I like black coffee.").status_code == 409
    assert "No matching notes" in client.get("/", params={"q": "coffee"}).text
    assert "<code>- I like green tea.</code>" in client.get("/", params={"q": "tea"}).text
    assert submit(client, "remove", original="I like green tea.").status_code == 200
    reopened = TestClient(create_app(tmp_path))
    assert "No matching notes" in reopened.get("/", params={"q": "tea"}).text
    assert "I like green tea." not in (tmp_path / "personal" / "MEMORY.md").read_text()

    # A numbered note is literal text, including when selected for correction or removal.
    assert submit(reopened, "add", "1. archive").status_code == 200
    assert submit(reopened, "remove", original="1. archive").status_code == 200


def conversation(
    client, name, arguments, message="Test", *, book="personal", session=None, headers=None
):
    base = "/api/" + book
    current = session or client.get(base + "/workspace").json()["session"]
    response = client.post(
        base + "/conversation",
        json={"name": name, "arguments": arguments, "message": message, "session": current},
        headers=headers,
    )
    assert response.is_success, response.text
    return [json.loads(line) for line in response.text.splitlines()]


def test_conversation_evidence_survives_edit_and_session_change(tmp_path):
    client = TestClient(create_app(tmp_path))
    root = "/api/personal"
    session = client.get(root + "/workspace").json()["session"]

    def run(name, **args):
        return conversation(client, name, args)[-1]["turn"]

    created = run("create_document", path="project/notes.md", text="# Project\n")
    assert created["ok"] and "+# Project" in created["changes"][0]["diff"]
    files = {f["path"]: f for f in client.get(root + "/workspace").json()["files"]}
    assert files["AGENTS.md"]["injected"] and not files["project/notes.md"]["source"]
    doc = client.get(root + "/file", params={"path": "project/notes.md"}).json()
    assert client.put(root + "/file", json=dict(doc, content="# Decisions")).status_code == 200
    assert client.put(root + "/file", json=doc).status_code == 409
    assert client.get("/api/work/file", params={"path": doc["path"]}).status_code == 404
    saved = run("append_daily_note", text="Turquoise calendar")
    hit = run("memory_search", query="turquoise", corpus="memory")["result"]["results"][0]
    assert hit["path"] == saved["changes"][0]["path"]
    assert run("new_session")["ok"]
    client = TestClient(create_app(tmp_path))
    history = client.get(root + "/conversation", params={"session": session}).json()["turns"]
    assert [t["name"] for t in history] == [
        "create_document",
        "edit_document",
        "append_daily_note",
        "memory_search",
        "new_session",
    ]
    assert client.get("/api/work/conversation", params={"session": session}).json()["turns"] == []
    assert conversation(client, "add_memory_entry", {}, session=session)[-1]["type"] == "error"


@pytest.mark.parametrize("key_source", ["tab", "python"])
def test_chat_stream_records_actual_sdk_tool_and_live_subject_events(
    tmp_path, monkeypatch, key_source
):
    from demo import provider

    client = TestClient(create_app(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    refused = conversation(client, "chat", {"text": "Hello"})[-1]["turn"]
    assert not refused["ok"] and "OPENAI_API_KEY" in refused["error"]

    answers = iter(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "append_daily_note",
                            "arguments": '{"text":"Test journal"}',
                        },
                    }
                ],
            },
            {"role": "assistant", "content": "Saved."},
        ]
    )

    def model(messages, tools):
        assert provider.credentials()[0] == "offline-adapter-test"
        answer = next(answers)
        if answer.get("content"):
            provider.notify("text", text=answer["content"])
        return answer, {}

    monkeypatch.setattr(provider, "complete", model)
    if key_source == "python":
        client = TestClient(create_app(tmp_path, api_key="offline-adapter-test"))
        status = client.get("/api/personal/workspace")
        assert status.json()["provider"] and "offline-adapter-test" not in status.text
        key = {}
    else:
        key = {"X-Model-Key": "offline-adapter-test"}
    frames = conversation(client, "chat", {"text": "Write in my test journal"}, headers=key)
    assert [f["type"] for f in frames] == [
        "start",
        "prompt",
        "tool_start",
        "tool_end",
        "text",
        "done",
    ]
    turn = frames[-1]["turn"]
    assert turn["result"]["reply"] == "Saved." and turn["ok"]
    assert turn["calls"][0]["result"]["path"] == turn["changes"][0]["path"]
    assert (
        "+- Test journal" in turn["changes"][0]["diff"]
        or "+Test journal" in turn["changes"][0]["diff"]
    )
    assert "offline-adapter-test" not in json.dumps(frames)
    history = client.get("/api/personal/conversation", params={"session": turn["session"]})
    assert "offline-adapter-test" not in history.text

    async def chunks(messages):
        yield "Subject opened."

    monkeypatch.setattr(provider, "stream_text", chunks)
    frames = conversation(client, "stream", {"subject": "project", "query": "Plan"}, headers=key)
    assert any(row.get("event", {}).get("text") == "Subject opened." for row in frames)
    assert frames[-1]["turn"]["ok"]


def test_legacy_notebook_section_can_still_be_updated(tmp_path):
    client = TestClient(create_app(tmp_path))
    root = "/api/personal"
    client.get(root + "/workspace")
    # The previous notebook stored its list under this heading.
    doc = client.get(root + "/file", params={"path": "MEMORY.md"}).json()
    content = doc["content"] + "\n## Notlarım\n\n- original note\n"
    assert client.put(root + "/file", json=dict(doc, content=content)).is_success
    data = {"book": "personal", "text": "original note"}
    assert client.post("/notes", data=dict(data, action="add")).status_code == 409
    assert client.post(
        "/notes", data=dict(data, action="replace", original="original note", text="edited")
    ).is_success
    assert client.post("/notes", data=dict(data, action="remove", original="edited")).is_success


def test_model_access_checks_only_metadata_with_effective_key(tmp_path, monkeypatch):
    import httpx
    from demo import provider

    client = TestClient(create_app(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://provider.example/v1")
    monkeypatch.setenv("OPENAI_MODEL", "test/model")
    calls = []

    def lookup(url, headers, timeout):
        calls.append((url, headers))
        status = 200 if headers["Authorization"] == "Bearer tab-test" else 401
        return httpx.Response(status, json={"id": "test/model"}, request=httpx.Request("GET", url))

    monkeypatch.setattr(provider.httpx, "get", lookup)
    assert client.get("/api/personal/workspace").json()["provider"] is False
    assert client.post("/api/personal/model/check").status_code == 409
    assert calls == []
    monkeypatch.setenv("OPENAI_API_KEY", "server-test")
    rejected = client.post("/api/personal/model/check")
    assert rejected.status_code == 403 and "server-test" not in rejected.text
    configured = TestClient(create_app(tmp_path / "another-app", api_key="python-test"))
    assert configured.post("/api/personal/model/check").status_code == 403
    accepted = configured.post("/api/personal/model/check", headers={"X-Model-Key": "tab-test"})
    assert accepted.json() == {"model": "test/model"}
    assert calls == [
        (
            "https://provider.example/v1/models/test%2Fmodel",
            {"Authorization": "Bearer server-test"},
        ),
        (
            "https://provider.example/v1/models/test%2Fmodel",
            {"Authorization": "Bearer python-test"},
        ),
        ("https://provider.example/v1/models/test%2Fmodel", {"Authorization": "Bearer tab-test"}),
    ]
