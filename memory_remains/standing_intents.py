"""Store event-conditioned reminders and claim the ones that fit the next user prompt."""

from collections.abc import Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from memory_remains._icu import is_letter_or_number, lowercase, normalize_nfc, script_name
from memory_remains.bootstrap._js import js_trim, utf16_len

_STATUSES = ("pending", "armed", "fired", "done", "cancelled", "expired")
_DAY = 86_400_000


@dataclass(frozen=True)
class IntentAudience:
    """Authenticated identities from the host for one conversation."""

    provider: str
    sender_id: str
    conversation_id: str = ""
    account_id: str = "default"

    def __post_init__(self):
        for field in ("provider", "sender_id", "conversation_id", "account_id"):
            value = getattr(self, field)
            if not isinstance(value, str):
                raise TypeError(f"{field} must be a string")
            object.__setattr__(self, field, js_trim(value))
        object.__setattr__(self, "provider", lowercase(self.provider))
        object.__setattr__(self, "account_id", self.account_id or "default")
        if not self.provider or not self.sender_id or self.sender_id.lower() == "unknown":
            raise ValueError("Standing intents require an authenticated channel and sender")

    def sender_scope(self):
        return json.dumps([self.provider, self.account_id, self.sender_id])

    def channel_scope(self, scope):
        if scope == "anywhere":
            return None
        identity = self.provider if scope == "channel" else self.conversation_id
        if not identity:
            raise ValueError("A conversation-scoped reminder requires a conversation identity")
        return json.dumps([scope, self.provider, self.account_id, identity])


def _terms(text):
    normalized = normalize_nfc(lowercase(text))
    return "".join(c if c in "_-" or is_letter_or_number(c) else " " for c in normalized).split()


def _unspaced(text):
    return any(script_name(c) in (b"Hani", b"Hira", b"Kana", b"Hang") for c in text)


def _matches_keyword(keyword, normalized, terms):
    words = _terms(keyword)
    return bool(words) and all(w in normalized if _unspaced(w) else w in terms for w in words)


def _required(value, field, limit):
    text = js_trim(value) if isinstance(value, str) else ""
    if not text or utf16_len(text) > limit:
        raise ValueError(f"{field} requires 1 to {limit} characters")
    return text


def _limit(value, field, minimum):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or not minimum <= value <= 2**53 - 1:
        raise ValueError(f"Invalid {field}")
    return value


def _public(row):
    return {
        **json.loads(row["details"]),
        "status": row["status"],
        "fireCount": row["fires"],
        "lastFiredAt": row["last_fired"],
    }


def render_standing_intents(intents):
    if not intents:
        return ""
    lines = []
    for record in intents:
        day = datetime.fromtimestamp(record["createdAt"] / 1000, UTC).date()
        lines.append(f"Standing intent (created {day}): {record['description']}")
    return "<standing_intents>\n" + "\n".join(lines) + "\n</standing_intents>"


class StandingIntentStore:
    def __init__(self, path: Path, agent_id: str):
        self.path = path
        self.agent = agent_id

    @contextmanager
    def _transaction(self, audience, now, *, create=False):
        if not isinstance(audience, IntentAudience):
            raise TypeError("Standing intents require an authenticated audience")
        if not create and not self.path.exists():
            yield None
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            if create:
                db.execute("""CREATE TABLE IF NOT EXISTS intents (
                    id TEXT PRIMARY KEY, agent TEXT NOT NULL, creator TEXT NOT NULL,
                    channel TEXT, sender TEXT, created INTEGER NOT NULL, expires INTEGER NOT NULL,
                    status TEXT NOT NULL, fires INTEGER NOT NULL DEFAULT 0, last_fired INTEGER,
                    cooldown INTEGER NOT NULL, max_fires INTEGER NOT NULL, details TEXT NOT NULL)""")
                db.execute(
                    "CREATE INDEX IF NOT EXISTS active_intents ON intents(agent,status,created,id)"
                )
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS intent_terms USING fts5(keywords)")
            db.execute(
                """UPDATE intents SET status='expired'
                WHERE agent=? AND status IN ('pending','armed','fired') AND expires<=?""",
                (self.agent, now),
            )
            db.execute(
                """UPDATE intents SET status='armed' WHERE agent=? AND status='fired'
                AND last_fired + cooldown * 1000 <= ? AND fires < max_fires""",
                (self.agent, now),
            )
            yield db

    def create(self, params: Mapping, audience: IntentAudience, session_id: str, now: int):
        scope = params.get("scope", "channel")
        sender_scope = params.get("senderScope", "sender")
        if scope not in ("conversation", "channel", "anywhere") or sender_scope not in (
            "sender",
            "anyone",
        ):
            raise ValueError("Invalid standing intent scope")
        description = _required(params.get("description"), "description", 500)
        raw = params.get("triggerKeywords")
        if not isinstance(raw, list) or not raw:
            raise ValueError("triggerKeywords must be a non-empty string array")
        keywords = list(
            dict.fromkeys(lowercase(_required(k, "triggerKeywords entry", 120)) for k in raw)
        )
        if len(keywords) > 24:
            raise ValueError("triggerKeywords must contain at most 24 entries")
        expires = now + 90 * _DAY
        if "expiresAt" in params:
            try:
                end = datetime.fromisoformat(params["expiresAt"])
                expires = int((end if end.tzinfo else end.replace(tzinfo=UTC)).timestamp() * 1000)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError("expiresAt must be a future ISO 8601 timestamp") from error
            if expires <= now:
                raise ValueError("expiresAt must be a future ISO 8601 timestamp")
        max_fires = _limit(params.get("maxFires", 3), "maxFires", 1)
        cooldown = _limit(params.get("cooldownSeconds", 86400), "cooldownSeconds", 0)
        channel = audience.channel_scope(scope)
        creator = audience.sender_scope()
        sender = creator if sender_scope == "sender" else None
        ident = str(uuid4())
        record = {
            "id": ident,
            "description": description,
            "triggerKeywords": keywords,
            "triggerEmbedding": None,
            "scope": scope,
            "channelScope": json.loads(channel)[-1] if channel else None,
            "senderScope": audience.sender_id if sender else None,
            "creatorSender": audience.sender_id,
            "createdAt": now,
            "expiresAt": expires,
            "maxFires": max_fires,
            "cooldownSeconds": cooldown,
            "sourceSessionId": session_id,
        }
        with self._transaction(audience, now, create=True) as db:
            row = db.execute(
                """INSERT INTO intents (id,agent,creator,channel,sender,created,expires,status,
                                cooldown,max_fires,details) VALUES (?,?,?,?,?,?,?,'armed',?,?,?)""",
                (
                    ident,
                    self.agent,
                    creator,
                    channel,
                    sender,
                    now,
                    expires,
                    cooldown,
                    max_fires,
                    json.dumps(record),
                ),
            )
            db.execute(
                "INSERT INTO intent_terms(rowid,keywords) VALUES (?,?)",
                (row.lastrowid, json.dumps(keywords, ensure_ascii=False)),
            )
        return {**record, "status": "armed", "fireCount": 0, "lastFiredAt": None}

    def list(self, audience, now, status=None):
        if status is not None and status not in _STATUSES:
            raise ValueError("Invalid standing intent status")
        with self._transaction(audience, now) as db:
            if db is None:
                return []
            return [
                _public(r)
                for r in db.execute(
                    """SELECT * FROM intents WHERE agent=?
                       AND (? IS NULL OR status=?) ORDER BY created,id""",
                    (self.agent, status, status),
                )
            ]

    def cancel(self, ident, audience, now):
        ident = _required(ident, "id", 200)
        with self._transaction(audience, now) as db:
            if db is None:
                return None
            row = db.execute(
                """UPDATE intents SET status='cancelled' WHERE id=? AND agent=?
                AND status IN ('armed','pending','fired') RETURNING *""",
                (ident, self.agent),
            ).fetchone()
            return _public(row) if row is not None else None

    def match(self, prompt, audience, now):
        normalized = normalize_nfc(lowercase(prompt))
        terms = set(_terms(normalized))
        if not terms:
            return []
        channels = [
            audience.channel_scope("channel"),
            audience.channel_scope("conversation") if audience.conversation_id else None,
        ]
        query = """SELECT i.* FROM intents AS i WHERE i.agent=? AND i.status='armed' AND
                   (i.channel IS NULL OR i.channel IN (?,?)) AND (i.sender IS NULL OR i.sender=?)"""
        args = (self.agent, *channels, audience.sender_scope())
        fts = " OR ".join('"' + term + '"' for term in sorted(terms))
        lanes = [
            (
                " AND i.rowid IN (SELECT rowid FROM intent_terms WHERE intent_terms MATCH ?)",
                (*args, fts),
            )
        ]
        if _unspaced(normalized):
            lanes.append(("", args))
        selected = []
        with self._transaction(audience, now) as db:
            if db is None:
                return []
            remaining = 256
            for clause, params in lanes:
                for r in db.execute(
                    query + clause + " ORDER BY i.created,i.id LIMIT ?", (*params, remaining)
                ):
                    remaining -= 1
                    record = _public(r)

                    if not any(
                        _matches_keyword(k, normalized, terms) for k in record["triggerKeywords"]
                    ):
                        continue
                    record["fireCount"] += 1
                    record["lastFiredAt"] = now
                    record["status"] = (
                        "done" if record["fireCount"] >= record["maxFires"] else "fired"
                    )
                    if utf16_len(render_standing_intents([*selected, record])) > 1200:
                        continue
                    db.execute(
                        "UPDATE intents SET fires=?,last_fired=?,status=? WHERE id=?",
                        (record["fireCount"], now, record["status"], record["id"]),
                    )
                    selected.append(record)
                    if len(selected) == 3:
                        return selected
        return selected


def intent_tool_definition():
    return {
        "name": "intent",
        "description": "Create, list or cancel a reminder that triggers on a later user message.",
        "parameters": {
            "type": "object",
            "required": ["action"],
            "additionalProperties": False,
            "properties": {
                "action": {"type": "string", "enum": ["create", "list", "cancel"]},
                "id": {"type": "string"},
                "description": {"type": "string"},
                "triggerKeywords": {"type": "array", "items": {"type": "string"}},
                "scope": {
                    "type": "string",
                    "enum": ["conversation", "channel", "anywhere"],
                    "default": "channel",
                },
                "senderScope": {
                    "type": "string",
                    "enum": ["sender", "anyone"],
                    "default": "sender",
                },
                "expiresAt": {"type": "string"},
                "maxFires": {"type": "integer", "minimum": 1},
                "cooldownSeconds": {"type": "integer", "minimum": 0},
                "status": {"type": "string", "enum": list(_STATUSES)},
            },
        },
    }


def execute_intent(store, args, audience, session_id, now):
    action = args.get("action")
    if action == "list":
        return {"intents": store.list(audience, now, args.get("status"))}
    if action == "cancel":
        record = store.cancel(args.get("id"), audience, now)
        return {"cancelled": record is not None, "intent": record}
    if action == "create":
        record = store.create(args, audience, session_id, now)
        scope = {
            "channel": "for this channel",
            "conversation": "for this conversation",
            "anywhere": "everywhere",
        }[record["scope"]]
        return {
            "intent": record,
            "message": f"Intent is armed {scope}. The system injects the reminder automatically when it triggers. Do not deliver it early or cancel it unless the user asks.",
        }
    raise ValueError("action must be create, list, or cancel")
