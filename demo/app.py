"""Serve the local SDK console and bookmarks made by the earlier notebook."""

import time
from functools import lru_cache
import os
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

from pydantic import BaseModel, Field
from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from demo import CONSOLE_TITLE, LEGACY_NOTEBOOK_DIR_ENV, NOTEBOOK_DIR_ENV
from demo.console import Console, GROUPS, VERSION
from demo.provider import check_model_access, configured_key, model_name
from demo import conversation
from memory_remains import CurationError, __version__
from memory_remains.project_name import DISPLAY_NAME, workspace_state_dir

HERE = Path(__file__).resolve().parent
Book = Literal["personal", "work"]
BOOKS = {"personal": "Personal", "work": "Work"}
SECTION = "Notes"
NOTE_SECTIONS = {SECTION, "Notlarım"}  # Original notebooks use the Turkish heading.


class ChatTurn(BaseModel):
    arguments: dict = Field(default_factory=dict)
    name: str = Field(max_length=100)
    message: str = Field(max_length=16000)
    session: str = Field(max_length=256)


class FileEdit(BaseModel):
    path: str
    content: str = Field(max_length=4 * 1024 * 1024)
    revision: str = Field(min_length=64, max_length=64)


MESSAGES = {
    "add": "Note saved.",
    "replace": "Note updated.",
    "remove": "Note removed.",
    "pending": "Note saved. The search index still needs a refresh.",
}


def read_source(memory, path, start, count):
    page = memory.get(path, from_line=start, lines=count)
    if page.get("status") != "ok":
        raise HTTPException(503, "The source could not be read.")
    # The SDK can append a continuation hint after the actual source lines.
    return page["text"].split("\n")[: page["lines"]], page.get("nextFrom")


def entries(memory):
    """Present only the Markdown list managed by this example, using SDK line numbers."""
    result = []
    start = 1
    section = ""
    while True:
        lines, next_start = read_source(memory, "MEMORY.md", start, 120)
        for number, line in enumerate(lines, start):
            if line.startswith("## "):
                section = line[3:]
            elif section in NOTE_SECTIONS and line.startswith("- "):
                result.append({"line": number, "text": line[2:], "section": section})
        if next_start is None:
            return result
        start = next_start


def create_app(workspace: Path | None = None, *, api_key: str | None = None) -> FastAPI:
    """Build the SDK console with an optional server-side OpenAI-compatible API key."""
    root = workspace or Path(
        os.environ.get(NOTEBOOK_DIR_ENV)
        or os.environ.get(LEGACY_NOTEBOOK_DIR_ENV)
        or workspace_state_dir(Path.home()) / "notebook"
    )
    app = FastAPI(title=CONSOLE_TITLE, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")

    @lru_cache(maxsize=len(BOOKS))
    def console(book: Book):
        c = Console(root / book)
        conversation.initialize(c)
        return c

    # lru_cache permits concurrent cache misses. Open one SDK owner per workspace.
    init_lock = Lock()

    def selected(book):
        with init_lock:
            return console(book)

    def open_book(book):
        return selected(book).memory

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and request.headers.get("sec-fetch-site") == "cross-site"
        ):
            from fastapi.responses import JSONResponse

            return JSONResponse({"detail": "Run this operation from the console."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = (
            "no-cache" if request.url.path.startswith("/static/") else "no-store"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/api/{book}/workspace")
    def workspace_state(book: Book):
        c = selected(book)
        with c.lock:
            return {
                "files": c.inventory(),
                "tools": c.specs(),
                "groups": GROUPS,
                "chunks": c.memory.store.count_chunks(),
                "index": c.memory.store.index_identity(),
                "version": VERSION,
                "sdk": __version__,
                "provider": bool(configured_key(api_key)),
                "model": model_name(),
                "providerHost": urlsplit(
                    os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
                ).hostname,
                "session": c.state().session_id,
                "sessions": [row["sessionId"] for row in c.sessions()],
            }

    def model_key(request: Request) -> str | None:
        key = request.headers.get("x-model-key")
        if key and len(key) > 2048:
            raise HTTPException(422, "Invalid model key.")
        return key or api_key

    @app.post("/api/{book}/model/check")
    def model_access(book: Book, request: Request):
        return check_model_access(model_key(request))

    @app.get("/api/{book}/conversation")
    def conversation_history(book: Book, session: str, before: int | None = None):
        return conversation.history(selected(book), session, before)

    @app.post("/api/{book}/conversation")
    def conversation_turn(book: Book, turn: ChatTurn, request: Request):
        c = selected(book)
        if turn.name not in c.tools and turn.name not in c.ops:
            raise HTTPException(404, "Unknown SDK operation.")
        key = model_key(request)
        return StreamingResponse(
            conversation.stream_turn(c, turn.name, turn.arguments, turn.message, turn.session, key),
            media_type="application/x-ndjson",
        )

    @app.get("/api/{book}/file")
    def open_file(book: Book, path: str):
        return selected(book).file(path)

    @app.put("/api/{book}/file")
    def save_file(book: Book, edit: FileEdit):
        c = selected(book)
        with c.lock:
            before = c.file(edit.path)
            start = time.monotonic()
            saved = c.save(edit.path, edit.content, edit.revision)
            conversation.file_edit(c, before, saved, start)
            return saved

    def page(request, memory, book, *, query="", notice="", error="", status=200):
        hits = []
        if query:
            answer = memory.search(query, corpus="memory")
            if answer.get("unavailable") or answer.get("disabled") or answer.get("error"):
                error = "Search is unavailable. Try again."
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
                "title": CONSOLE_TITLE,
                "project": DISPLAY_NAME,
                "sdk": __version__,
                "version": VERSION,
                "book": book,
                "books": BOOKS,
                "hits": hits,
                "query": query,
                "notice": notice,
                "error": error,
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
            request,
            open_book(book) if q.strip() else None,
            book,
            query=q.strip(),
            notice=MESSAGES.get(notice, ""),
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
            raise HTTPException(403, "Submit this change from the notebook.")
        with selected(book).lock:
            memory = open_book(book)
            saved = {note["text"]: note["section"] for note in entries(memory)}
            curator = memory.curator()
            if action != "add" and original not in saved:
                return page(
                    request,
                    memory,
                    book,
                    error="This note has changed. Check its current contents.",
                    status=409,
                )
            # Pass the full Markdown item to the curator. Its list-marker normalization
            # then preserves any number or bullet the user included in the note itself.
            old_item = "- " + original
            new_item = "- " + text.strip()
            try:
                if action == "remove":
                    written = curator.remove_memory_entry(old_item, section=saved[original])
                else:
                    if text.strip() in saved and (action == "add" or text.strip() != original):
                        return page(
                            request, memory, book, error="This note already exists.", status=409
                        )
                    if action == "add":
                        written = curator.add_memory_entry(SECTION, new_item)
                    else:
                        written = curator.replace_memory_entry(
                            old_item, new_item, section=saved[original]
                        )
            except CurationError:
                return page(
                    request,
                    memory,
                    book,
                    error="Could not update the note. Check that it fits on one line.",
                    status=422,
                )
        notice = "pending" if written.after_write_error else action
        return RedirectResponse("/?" + urlencode({"book": book, "notice": notice}), status_code=303)

    return app


app = create_app()
