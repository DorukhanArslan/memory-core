"""A local notebook over the public Memory, curator, search and read APIs."""

from functools import lru_cache
import os
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from demo import NOTEBOOK_DIR_ENV, NOTEBOOK_TITLE
from memory_core import CurationError, FeatureFlags, Memory, MemoryConfig
from memory_core.project_name import DISPLAY_NAME, STATE_DIRNAME

HERE = Path(__file__).resolve().parent
Book = Literal["personal", "work"]
BOOKS = {"personal": "Kişisel defter", "work": "İş defteri"}
SECTION = "Notlarım"
MESSAGES = {
    "add": "Not kaydedildi.",
    "replace": "Not güncellendi.",
    "remove": "Not unutuldu.",
    "pending": "Not dosyası güncellendi. Arama dizini henüz yenilenemedi.",
}


def read_source(memory, path, start, count):
    page = memory.get(path, from_line=start, lines=count)
    if page.get("status") != "ok":
        raise HTTPException(503, "Kaynak şu anda okunamıyor.")
    # The SDK can append a continuation hint after the actual source lines.
    return page["text"].split("\n")[: page["lines"]], page.get("nextFrom")


def entries(memory):
    """Present only the Markdown list managed by this example, using SDK line numbers."""
    result = []
    start = 1
    in_section = False
    while True:
        lines, next_start = read_source(memory, "MEMORY.md", start, 120)
        for number, line in enumerate(lines, start):
            if line.startswith("## "):
                in_section = line == f"## {SECTION}"
            elif in_section and line.startswith("- "):
                result.append({"line": number, "text": line[2:]})
        if next_start is None:
            return result
        start = next_start


def create_app(workspace: Path | None = None) -> FastAPI:
    root = workspace or Path(
        os.environ.get(NOTEBOOK_DIR_ENV) or Path.home() / STATE_DIRNAME / "notebook"
    )
    app = FastAPI(title=NOTEBOOK_TITLE, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    write_lock = Lock()

    @lru_cache(maxsize=len(BOOKS))
    def open_book(book: Book) -> Memory:
        folder = root / book
        return Memory.from_workspace(
            folder,
            config=MemoryConfig(
                workspace_dir=folder,
                flags=FeatureFlags(vector_search=False),
                openclaw_version="v2026.12.3",
            ),
        )

    def page(request, memory, book, *, query="", notice="", error="", draft="", status=200):
        notes = entries(memory)
        hits = []
        if query:
            answer = memory.search(query, corpus="memory")
            if answer.get("unavailable") or answer.get("disabled") or answer.get("error"):
                error = "Arama şu anda kullanılamıyor. Tekrar deneyebilirsin."
                status = 503
            for hit in answer.get("results", []):
                start, end = hit["startLine"], hit["endLine"]
                source, _ = read_source(memory, hit["path"], start, end - start + 1)
                hits.append(
                    {
                        "path": hit["path"],
                        "start": start,
                        "end": end,
                        "source": source,
                        "snippet": hit["snippet"].split("\n\nSource: ")[0],
                    }
                )
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "title": NOTEBOOK_TITLE,
                "project": DISPLAY_NAME,
                "book": book,
                "books": BOOKS,
                "notes": notes,
                "hits": hits,
                "query": query,
                "notice": notice,
                "error": error,
                "draft": draft,
            },
            status_code=status,
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/")
    def index(
        request: Request,
        book: Book = "personal",
        q: Annotated[str, Query(max_length=200)] = "",
        notice: str = "",
    ):
        return page(
            request, open_book(book), book, query=q.strip(), notice=MESSAGES.get(notice, "")
        )

    @app.post("/notes")
    def change(
        request: Request,
        book: Annotated[Book, Form()],
        action: Annotated[Literal["add", "replace", "remove"], Form()],
        text: Annotated[str, Form(max_length=500)] = "",
        original: Annotated[str, Form(max_length=500)] = "",
    ):
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Bu değişikliği defterden yap.")
        with write_lock:
            memory = open_book(book)
            saved = {note["text"] for note in entries(memory)}
            curator = memory.curator()
            if action != "add" and original not in saved:
                return page(
                    request,
                    memory,
                    book,
                    error="Bu not değişmiş. Güncel kaydı kontrol et.",
                    status=409,
                )
            # Pass the full Markdown item to the curator. Its list-marker normalization
            # then preserves any number or bullet the user included in the note itself.
            old_item = "- " + original
            new_item = "- " + text.strip()
            try:
                if action == "remove":
                    written = curator.remove_memory_entry(old_item, section=SECTION)
                else:
                    if text.strip() in saved and (action == "add" or text.strip() != original):
                        return page(
                            request, memory, book, error="Bu not zaten defterde.", status=409
                        )
                    if action == "add":
                        written = curator.add_memory_entry(SECTION, new_item)
                    else:
                        written = curator.replace_memory_entry(old_item, new_item, section=SECTION)
            except CurationError:
                return page(
                    request,
                    memory,
                    book,
                    error="Kayıt değiştirilemedi. Notu tek satır olarak kontrol et.",
                    draft=text if action == "add" else "",
                    status=422,
                )
        notice = "pending" if written.after_write_error else action
        return RedirectResponse("/?" + urlencode({"book": book, "notice": notice}), status_code=303)

    return app


app = create_app()
