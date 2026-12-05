"""The browser's forms operate on the installed SDK's real workspace and index."""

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
