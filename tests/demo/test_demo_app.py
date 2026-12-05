"""The browser's forms operate on the installed SDK's real workspace and index."""

import json

from fastapi.testclient import TestClient

from demo.app import create_app


def test_notebook_lifecycle_and_workspace_isolation(tmp_path):
    def submit(client, action, text="", original=""):
        return client.post(
            "/notes",
            data={"book": "personal", "action": action, "text": text, "original": original},
        )

    client = TestClient(create_app(tmp_path))
    assert submit(client, "add", "Sade kahve severim.").status_code == 200
    assert submit(client, "add", "Sade kahve severim.").status_code == 409
    client = TestClient(create_app(tmp_path))
    hit = client.get("/", params={"q": "kahve"})
    assert "MEMORY.md · Satır" in hit.text and "<code>- Sade kahve severim.</code>" in hit.text
    other = client.get("/", params={"q": "kahve", "book": "work"})
    assert (
        "Eşleşen not yok" in other.text and "<code>- Sade kahve severim.</code>" not in other.text
    )
    assert submit(client, "replace", "Yeşil çay severim.", "Sade kahve severim.").status_code == 200
    assert submit(client, "remove", original="Sade kahve severim.").status_code == 409
    assert "Eşleşen not yok" in client.get("/", params={"q": "kahve"}).text
    assert "<code>- Yeşil çay severim.</code>" in client.get("/", params={"q": "çay"}).text
    assert submit(client, "remove", original="Yeşil çay severim.").status_code == 200
    reopened = TestClient(create_app(tmp_path))
    assert "Eşleşen not yok" in reopened.get("/", params={"q": "çay"}).text
    assert "Yeşil çay severim." not in (tmp_path / "personal" / "MEMORY.md").read_text()

    # A numbered note is literal text, including when selected for correction or removal.
    assert submit(reopened, "add", "1. arşiv").status_code == 200
    assert submit(reopened, "remove", original="1. arşiv").status_code == 200


def conversation(
    client, name, arguments, message="Deneme", *, book="personal", session=None, headers=None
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

    created = run("create_document", path="proje/notlar.md", text="# Proje\n")
    assert created["ok"] and "+# Proje" in created["changes"][0]["diff"]
    files = {f["path"]: f for f in client.get(root + "/workspace").json()["files"]}
    assert files["AGENTS.md"]["injected"] and not files["proje/notlar.md"]["source"]
    doc = client.get(root + "/file", params={"path": "proje/notlar.md"}).json()
    assert client.put(root + "/file", json=dict(doc, content="# Kararlar")).status_code == 200
    assert client.put(root + "/file", json=doc).status_code == 409
    assert client.get("/api/work/file", params={"path": doc["path"]}).status_code == 404
    saved = run("append_daily_note", text="Turkuaz takvim")
    hit = run("memory_search", query="turkuaz", corpus="memory")["result"]["results"][0]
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


def test_chat_stream_records_actual_sdk_tool_and_live_subject_events(tmp_path, monkeypatch):
    from demo import provider

    client = TestClient(create_app(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    refused = conversation(client, "chat", {"text": "Merhaba"})[-1]["turn"]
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
                            "arguments": '{"text":"Test günlüğü"}',
                        },
                    }
                ],
            },
            {"role": "assistant", "content": "Kaydettim."},
        ]
    )

    def model(messages, tools):
        assert provider.credentials()[0] == "offline-adapter-test"
        answer = next(answers)
        if answer.get("content"):
            provider.notify("text", text=answer["content"])
        return answer, {}

    monkeypatch.setattr(provider, "complete", model)
    key = {"X-Model-Key": "offline-adapter-test"}
    frames = conversation(client, "chat", {"text": "Test günlüğü yaz"}, headers=key)
    assert [f["type"] for f in frames] == [
        "start",
        "prompt",
        "tool_start",
        "tool_end",
        "text",
        "done",
    ]
    turn = frames[-1]["turn"]
    assert turn["result"]["reply"] == "Kaydettim." and turn["ok"]
    assert turn["calls"][0]["result"]["path"] == turn["changes"][0]["path"]
    assert (
        "+- Test günlüğü" in turn["changes"][0]["diff"]
        or "+Test günlüğü" in turn["changes"][0]["diff"]
    )
    assert "offline-adapter-test" not in json.dumps(frames)

    async def chunks(messages):
        yield "Konu açıldı."

    monkeypatch.setattr(provider, "stream_text", chunks)
    frames = conversation(client, "stream", {"subject": "proje", "query": "Plan"}, headers=key)
    assert any(row.get("event", {}).get("text") == "Konu açıldı." for row in frames)
    assert frames[-1]["turn"]["ok"]
