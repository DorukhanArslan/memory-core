"""Local workspaces and the public SDK calls exposed by the browser console."""

from __future__ import annotations

import asyncio
import inspect
import os
import time
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from pathlib import Path
from threading import RLock
from typing import Literal, get_type_hints
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ConfigDict, create_model

from memory_remains import FeatureFlags, HostKit, HostSessionRunner, Memory, MemoryConfig, SessionState
from memory_remains.atomic_publication import (
    MemoryWriteConflictError,
    commit_memory_content,
    hash_memory_content,
    publish_bootstrap_file,
)
from memory_remains.automation import AutomationJob, FileAutomationStore
from memory_remains.bootstrap.files import read_workspace_bootstrap_file
from memory_remains.consolidation import (
    MemoryArtifactProvenanceStore,
    audit_short_term_promotion_artifacts,
    ingest_daily_memory_signals,
    repair_short_term_promotion_artifacts,
    run_dreaming_sweep,
    run_short_term_promotion,
)
from memory_remains.live import LiveIdentityStore, LiveTurnContext, SubjectMemory
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_visibility import SessionVisibilityContext, SessionVisibilityPolicy

VERSION = "v2026.12.4"
ZONE = "Europe/Istanbul"
SESSION_KEY = "agent:main:dm:console"
TEMPLATES = {
    "AGENTS.md": "# Workspace instructions\n\nCite the memory source you use when answering.\n",
    "IDENTITY.md": "# Identity\n\nLocal memory assistant.\n",
    "SOUL.md": "# Style\n\nUse clear, concise English.\n",
}
GROUPS = {
    "recall": "Search & sources",
    "write": "Memory writing",
    "session": "Sessions & chat",
    "maintenance": "Index & maintenance",
    "live": "Subject memory",
}
TOOL_NAMES = {
    "memory_search": "Search memory",
    "memory_get": "Read source lines",
    "add_memory_entry": "Save a memory",
    "replace_memory_entry": "Update a note",
    "remove_memory_entry": "Forget a note",
    "upsert_user_directive": "Set a user preference",
    "append_daily_note": "Append a daily note",
    "set_proactive_preferences": "Set proactive preferences",
}


def as_data(value):
    """Some SDK records contain read-only mappings which deepcopy cannot serialize."""
    if hasattr(value, "to_json"):
        return as_data(value.to_json())
    if is_dataclass(value):
        return {f.name: as_data(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {k: as_data(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [as_data(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def operation(group, label, method, *, provider=False):
    def decorate(function):
        hints = get_type_hints(function)
        params = inspect.signature(function).parameters
        model = create_model(
            function.__name__,
            __config__=ConfigDict(extra="forbid"),
            **{
                k: (hints[k], ... if p.default is p.empty else p.default)
                for k, p in params.items()
                if k != "self"
            },
        )
        function.inputs = model
        function.spec = {
            "name": function.__name__,
            "group": group,
            "label": label,
            "method": method,
            "provider": provider,
            "parameters": model.model_json_schema(),
        }
        return function

    return decorate


class Console:
    def __init__(self, folder: Path):
        self.root = folder.resolve()
        config = MemoryConfig(
            self.root, flags=FeatureFlags(vector_search=False))
        self.catalog = MemorySessionCatalog(
            config.resolved_store_path().with_name("sessions.sqlite")
        )
        authority = SessionVisibilityContext.from_catalog(
            self.catalog, SessionVisibilityPolicy(visibility="self")
        )
        provenance = MemoryArtifactProvenanceStore(
            config.resolved_store_path().with_name("provenance.sqlite")
        )
        self.memory = Memory.from_workspace(
            self.root,
            config=config,
            session_catalog=self.catalog,
            artifact_provenance=provenance,
            session_visibility=authority,
            reindex=False,
        )
        self.automation = FileAutomationStore(self.root)
        self.kit = HostKit(
            self.memory,
            templates=TEMPLATES,
            artifact_provenance=provenance,
            timezone=ZONE,
            automation_store=self.automation,
            dreaming_enabled=True,
        )
        self.kit.ensure()
        self.memory.store.reindex(self.memory.workspace)
        self.lock = RLock()
        self.ops = {
            name: getattr(self, name)
            for name, method in vars(type(self)).items()
            if hasattr(method, "spec")
        }
        self.tools = {t["name"]: t for t in self.kit.tools(dated_daily_notes=True)}
        entry = self.catalog.get_session_entry(SESSION_KEY)
        if not entry:
            self.catalog.upsert_session(
                SESSION_KEY, {"sessionId": uuid4().hex, "chatType": "direct"}
            )

    def state(self):
        entry = self.catalog.get_session_entry(SESSION_KEY)
        return SessionState(SESSION_KEY, entry["sessionId"], entry=entry)

    def inventory(self):
        items = []
        recalled = {f.rel_path for f in self.memory.workspace.discover_indexable_files()}
        injected = {
            Path(f.path).relative_to(self.root).as_posix()
            for f in self.kit.before_turn(self.state(), ensure=False).workspace.files
            if Path(f.path).is_absolute() and Path(f.path).is_relative_to(self.root)
        }
        for parent, dirs, names in os.walk(self.root):
            # Also include nested SDK-generated Markdown, such as dream journals.
            dirs[:] = sorted(d for d in dirs if d != ".git" and not (Path(parent) / d).is_symlink())
            for name in sorted(names):
                path = Path(parent) / name
                if path.suffix.lower() != ".md" or path.is_symlink() or not path.is_file():
                    continue
                rel = path.relative_to(self.root).as_posix()
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    continue
                items.append(
                    {
                        "path": rel,
                        "size": stat.st_size,
                        "revisionTime": str(stat.st_mtime_ns),
                        "source": rel in recalled,
                        "injected": rel in injected,
                    }
                )
        return items

    def markdown_path(self, name):
        rel = Path(name)
        if (
            rel.is_absolute()
            or ".." in rel.parts
            or rel.suffix.lower() != ".md"
            or ".git" in rel.parts
        ):
            raise HTTPException(404, "Markdown file not found.")
        path = self.root / rel
        if path.resolve() != path:
            raise HTTPException(404, "Markdown file not found.")
        return path

    def file(self, name):
        path = self.markdown_path(name)
        if not path.is_file():
            raise HTTPException(404, "Markdown file not found.")
        doc = read_workspace_bootstrap_file(path, self.root, max_bytes=4 * 1024 * 1024)
        if doc.status != "ok":
            raise HTTPException(422, doc.reason or "Could not read the file.")
        return {
            "path": path.relative_to(self.root).as_posix(),
            "content": doc.content,
            "revision": hash_memory_content(doc.content),
        }

    def save(self, name, content, revision):
        current = self.file(name)
        if current["revision"] != revision:
            raise HTTPException(409, "The file has changed. Open the latest version to compare.")
        try:
            commit_memory_content(self.root / name, content=content, expected_hash=revision)
        except MemoryWriteConflictError:
            raise HTTPException(
                409, "The file has changed. Open the latest version to compare."
            ) from None
        try:
            self.refresh_file_index(name)
        except Exception:
            raise HTTPException(
                503, "File saved. Run Refresh the index to make it searchable."
            ) from None
        return self.file(name)

    def refresh_file_index(self, name):
        parts = Path(name).parts
        if len(parts) >= 3 and parts[0] == "subjects":
            self.subject(parts[1])  # Opens and refreshes this subject's own index.
        else:
            self.memory.store.reindex(self.memory.workspace)

    @operation("write", "Create a Markdown file", "publish_bootstrap_file")
    def create_document(self, path: str, text: str):
        target = self.markdown_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not publish_bootstrap_file(target, text):
            raise HTTPException(409, "This file already exists. Open it in the explorer to edit.")
        self.refresh_file_index(path)
        return {"path": path, "created": True}

    def specs(self):
        return [
            dict(
                t,
                label=TOOL_NAMES.get(k, k),
                group="recall" if k in {"memory_search", "memory_get"} else "write",
                method=k,
            )
            for k, t in self.tools.items()
        ] + [o.spec for o in self.ops.values()]

    def execute(self, name, args):
        if name not in self.ops:
            raise HTTPException(404, "Unknown SDK operation.")
        fn = self.ops[name]
        if fn.spec["provider"]:
            from demo.provider import credentials

            credentials()
        return as_data(fn(**fn.inputs.model_validate(args).model_dump()))

    @operation("session", "Inspect the model context", "HostKit.before_turn")
    def prompt(self, kind: Literal["main", "subagent", "cron"] = "main"):
        state = self.state()
        preview = self.kit.before_turn(
            SessionState.new(session_key=state.session_key, session_id=state.session_id, kind=kind),
            ensure=False,
        )
        return {
            "prompt": preview.system_prompt,
            "tools": [t["name"] for t in preview.tools],
            "files": [f.path for f in preview.workspace.files],
        }

    @operation("session", "Record a message", "MemorySessionCatalog.append_message")
    def append_message(self, text: str, role: Literal["user", "assistant"] = "user"):
        state = self.state()
        saved = self.catalog.append_message(
            state.session_id, {"role": role, "content": text}, session_key=SESSION_KEY
        )
        self.memory.store.reindex(self.memory.workspace)
        return saved

    @operation("session", "Reopen a conversation", "MemorySessionCatalog.read_continuation")
    def history(self, session_id: str = ""):
        return (
            self.catalog.read_continuation(
                session_id or self.state().session_id, session_key=SESSION_KEY
            )
            or {}
        )

    @operation("session", "List sessions", "MemorySessionCatalog.list_transcript_instances")
    def sessions(self):
        return self.catalog.list_transcript_instances(include_all_windows=True)

    def messages(self):
        return [
            event["message"]
            for event in self.history().get("events", [])
            if isinstance(event.get("message"), dict)
        ]

    @operation("session", "Archive the current session", "HostKit.on_new_session")
    def new_session(self):
        prior = self.state()
        opened = self.kit.on_new_session(
            prior, command="new", session_id=uuid4().hex, transcript=self.messages()
        )
        self.catalog.retain_transcript(SESSION_KEY, dict(prior.entry), provenance_known=True)
        self.catalog.upsert_session(SESSION_KEY, {**opened.session.entry, "chatType": "direct"})
        return {"session": opened.session.to_json(), "path": opened.saved.rel_path if opened.saved is not None else None}

    @operation("session", "Flush context to the journal", "HostKit.request_flush")
    def flush(self, text: str):
        state = self.state()
        request = self.kit.request_flush(state, transcript=self.messages())
        if request is None:
            return {"available": False}
        write = request.dispatch("write", {"path": request.target, "content": text})
        outcome = request.complete(state, error=write.get("error"))
        self.catalog.upsert_session(SESSION_KEY, dict(outcome.session.entry))
        return {"path": request.target, "write": write, "outcome": outcome}

    @operation("maintenance", "Inspect the index", "SQLiteMemoryStore.index_identity")
    def index(self):
        return {
            "identity": self.memory.store.index_identity(),
            "chunks": self.memory.store.count_chunks(),
            "sources": [f.rel_path for f in self.memory.workspace.discover_indexable_files()],
        }

    @operation("maintenance", "Refresh the index", "SQLiteMemoryStore.reindex")
    def reindex(self):
        count = self.memory.store.reindex(self.memory.workspace)
        return {"files": count, **self.index()}

    @operation("maintenance", "Audit maintenance records", "audit_short_term_promotion_artifacts")
    def audit(self):
        return audit_short_term_promotion_artifacts(self.memory.config, int(time.time() * 1000))

    @operation("maintenance", "Repair maintenance records", "repair_short_term_promotion_artifacts")
    def repair(self):
        return repair_short_term_promotion_artifacts(self.memory.config, int(time.time() * 1000))

    @operation("maintenance", "Promote to long-term memory", "run_short_term_promotion")
    def promote(self):
        return run_short_term_promotion(
            config=self.memory.config,
            store=self.memory.store,
            now_ms=int(time.time() * 1000),
            timezone=ZONE,
        )

    @operation("maintenance", "Run memory consolidation", "run_dreaming_sweep")
    def dream(self, phase: Literal["light", "rem", "deep"] = "light"):
        return run_dreaming_sweep(
            config=self.memory.config,
            store=self.memory.store,
            phase=phase,
            now_ms=int(time.time() * 1000),
            timezone=ZONE,
        )

    @operation("maintenance", "List scheduled jobs", "FileAutomationStore.list_jobs")
    def jobs(self):
        return self.automation.list_jobs(agent_id=self.memory.config.agent_id)

    @operation(
        "maintenance", "Write a heartbeat checklist", "FileAutomationStore.write_job_scratch"
    )
    def scratch(self, text: str):
        agent = self.memory.config.agent_id
        owner = self.automation.ensure_heartbeat_monitor(agent)
        current = self.automation.read_job_scratch(agent, owner.job_id)
        return self.automation.write_job_scratch(
            agent,
            owner.job_id,
            text,
            expected_revision=current.current_revision,
            expected_owner_generation=owner.generation,
        )

    @operation("maintenance", "Run a heartbeat", "HostKit.heartbeat_prompt")
    def heartbeat(self, reply: str = "HEARTBEAT_OK"):
        run = self.kit.heartbeat_prompt(self.state(), source="interval")
        result = {"turn": run.turn}
        if run.context is not None:
            result["outcome"] = run.complete(reply)
        return result

    def subject(self, subject: str):
        return SubjectMemory.open(
            workspace_dir=self.root, subject_id=subject, config=self.memory.config
        )

    @operation("live", "Save a subject note", "SubjectMemory.memory.curator")
    def subject_note(self, subject: str, text: str):
        return (
            self.subject(subject).memory.curator().add_memory_entry("Notes", text).to_tool_result()
        )

    @operation("live", "Prepare live session context", "SubjectMemory.prepare_live_turn")
    def live_context(self, subject: str, query: str):
        memory = self.subject(subject)
        return memory.prepare_live_turn(
            LiveTurnContext(subject, self.state().session_id, query),
            identity=LiveIdentityStore(self.root).load(),
        )

    @operation("session", "Chat with a model", "HostSessionRunner.run_turn", provider=True)
    def chat(self, text: str):
        from demo.provider import chat_turn

        return chat_turn(self, text)

    @operation(
        "live",
        "Summarize a conversation into subject memory",
        "SubjectMemory.record_session_summary",
        provider=True,
    )
    def summary(self, subject: str, transcript: str):
        from demo.provider import complete

        return self.subject(subject).record_session_summary(
            session_id=self.state().session_id,
            transcript=transcript,
            summary_llm=lambda messages: complete(messages)[0]["content"],
            timezone=ZONE,
        )

    @operation(
        "recall",
        "Search by semantic similarity",
        "OpenAICompatibleEmbeddingProvider + Memory.search",
        provider=True,
    )
    def hybrid(self, query: str):
        from demo.provider import hybrid_search

        return hybrid_search(self.root, query)

    def runner(self):
        return HostSessionRunner(
            self.kit, self.catalog, session=self.state(), interrupted_publication="openclaw"
        )

    @operation("session", "Run a tool within a session", "HostSessionRunner.run_turn")
    def manual_turn(
        self, text: str, tool: Literal["memory_search", "append_daily_note"] = "memory_search"
    ):
        args = {"query": text} if tool == "memory_search" else {"text": text}
        result, receipt = self.run_selected_tool(text, tool, args)
        return {"result": result, **receipt}

    def run_selected_tool(self, message, name, arguments):
        # A manual command is also a real conversation turn. Persist its selected
        # tool and genuine result so that a later model turn can see both.
        output = None

        async def execute(turn):
            nonlocal output
            identifier = uuid4().hex
            turn.record_message(
                {
                    "role": "assistant",
                    "content": [
                        {"type": "toolCall", "id": identifier, "name": name, "arguments": arguments}
                    ],
                }
            )
            output = await turn.dispatch_async(identifier, name, arguments)

        outcome = asyncio.run(self.runner().run_turn(message, execute=execute))
        return output, {
            "status": "ok" if outcome.ready else "error",
            "tools": outcome.tools,
            "index": outcome.index_status,
            "failures": as_data(outcome.failures),
        }

    @operation(
        "maintenance", "Collect journal signals for consolidation", "ingest_daily_memory_signals"
    )
    def ingest(self):
        return ingest_daily_memory_signals(
            config=self.memory.config,
            now_ms=int(time.time() * 1000),
            lookback_days=7,
            limit=100,
            timezone=ZONE,
        )

    @operation("maintenance", "Schedule a recurring job", "FileAutomationStore.save_jobs")
    def schedule(self, text: str, minutes: int = 60):
        if not 1 <= minutes <= 525600:
            raise ValueError("Choose an interval between 1 and 525600 minutes.")
        now = int(time.time() * 1000)
        job = AutomationJob(
            uuid4().hex,
            text,
            self.memory.config.agent_id,
            minutes * 60000,
            text,
            anchor_ms=now,
            created_at_ms=now,
            next_run_at_ms=now + minutes * 60000,
        )
        self.automation.save_jobs([job], expected_jobs=[(None, job)])
        return job

    @operation("maintenance", "Remove a scheduled job", "FileAutomationStore.save_jobs")
    def unschedule(self, job_id: str):
        if not any(job.id == job_id for job in self.jobs()):
            raise ValueError("Job not found in this workspace.")
        self.automation.save_jobs([], remove=[job_id])
        return {"removed": job_id}

    @operation("session", "Inspect LangGraph transcript rows", "langgraph.transcript_rows")
    def graph_rows(self):
        from memory_remains.adapters.langgraph import transcript_rows

        return transcript_rows(self.messages())

    @operation("session", "Redact sensitive text", "redact_sensitive_text")
    def redact(self, text: str):
        from memory_remains.redact import redact_sensitive_text

        return {"text": redact_sensitive_text(text)}

    @operation("live", "Stream a live model turn", "SubjectMemory.stream_live_turn", provider=True)
    def stream(self, subject: str, query: str):
        from demo.provider import credentials, stream_text

        credentials()
        memory = self.subject(subject)
        return memory.stream_live_turn(
            LiveTurnContext(subject, self.state().session_id, query),
            identity=LiveIdentityStore(self.root).load(),
            llm=stream_text,
        )
