"""Durable local conversation memory with FTS5 plus a fuzzy ranking fallback."""

from __future__ import annotations

import difflib
import hashlib
import logging
import math
import os
import re
import sqlite3
import struct
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

HISTORY_DB = Path(__file__).resolve().parents[1] / "data" / "conversation_history.sqlite3"
logger = logging.getLogger(__name__)
_EMBEDDER = None
_EMBEDDER_LOCK = threading.Lock()
_TOKEN_RE = re.compile(r"[\w'-]{2,}", re.UNICODE)
_TERM_ALIASES = {
    "fav": "favorite", "favs": "favorite", "favourite": "favorite",
    "favourites": "favorite", "birthdate": "birthday", "bday": "birthday",
}
_TERM_SEARCH_FORMS = {
    "favorite": ("favorite", "favourite", "fav", "favs", "favourites"),
    "birthday": ("birthday", "birthdate", "bday"),
}
_MEMORY_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "could", "did", "do",
    "does", "for", "from", "had", "has", "have", "he", "her", "him", "his", "how",
    "in", "is", "it", "its", "last", "me", "my", "of", "on", "or", "our", "past",
    "please", "remember", "recall", "said", "say", "she", "tell", "that", "the",
    "their", "them", "they", "this", "to", "told", "was", "we", "were", "what",
    "when", "where", "which", "who", "why", "will", "with", "would", "you", "your",
    "about", "chat", "chats", "conversation", "conversations", "earlier", "inside",
    "memory", "memories", "previous", "previously", "talk", "talked", "talking",
}


class _ClosingConnection(sqlite3.Connection):
    """Commit/rollback with the context manager, then release the DB handle."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def _connect() -> sqlite3.Connection:
    HISTORY_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(HISTORY_DB, timeout=8, factory=_ClosingConnection)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS turns (
        id INTEGER PRIMARY KEY, user_text TEXT NOT NULL, assistant_text TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL, session_id TEXT NOT NULL DEFAULT '')""")
    turn_columns = {row[1] for row in db.execute("PRAGMA table_info(turns)").fetchall()}
    if "session_id" not in turn_columns:
        db.execute("ALTER TABLE turns ADD COLUMN session_id TEXT NOT NULL DEFAULT ''")
    db.execute("CREATE INDEX IF NOT EXISTS turns_session_id_idx ON turns(session_id,id)")
    db.execute("""CREATE TABLE IF NOT EXISTS memories (
        id INTEGER PRIMARY KEY, content TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS memory_vectors (
        memory_id INTEGER PRIMARY KEY, content_hash TEXT NOT NULL, vector BLOB NOT NULL,
        updated_at REAL NOT NULL)""")
    try:
        db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
            user_text, assistant_text, content='turns', content_rowid='id')""")
        db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
            content, tags, content='memories', content_rowid='id')""")
        db.executescript("""
            CREATE TRIGGER IF NOT EXISTS turns_ai AFTER INSERT ON turns BEGIN
              INSERT INTO turns_fts(rowid,user_text,assistant_text) VALUES(new.id,new.user_text,new.assistant_text);
            END;
            CREATE TRIGGER IF NOT EXISTS turns_au AFTER UPDATE ON turns BEGIN
              INSERT INTO turns_fts(turns_fts,rowid,user_text,assistant_text) VALUES('delete',old.id,old.user_text,old.assistant_text);
              INSERT INTO turns_fts(rowid,user_text,assistant_text) VALUES(new.id,new.user_text,new.assistant_text);
            END;
            CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
              INSERT INTO memories_fts(rowid,content,tags) VALUES(new.id,new.content,new.tags);
            END;
        """)
    except sqlite3.OperationalError:
        pass
    return db


def _terms(query: str) -> list[str]:
    return list(dict.fromkeys(
        _TERM_ALIASES.get(token.casefold(), token.casefold())
        for token in _TOKEN_RE.findall(query)
    ))[:16]


def _search_terms(query: str) -> list[str]:
    all_terms = _terms(query)
    filtered = [term for term in all_terms if term not in _MEMORY_STOPWORDS]
    return filtered or all_terms


def _fts_query(terms: list[str]) -> str:
    """Expand common aliases so older, unnormalized chat rows remain searchable by FTS."""
    forms: list[str] = []
    for term in terms:
        forms.extend(_TERM_SEARCH_FORMS.get(term, (term,)))
    return " OR ".join('"' + term.replace('"', '""') + '"' for term in dict.fromkeys(forms))


def _with_date(row: dict[str, Any]) -> dict[str, Any]:
    row["date"] = datetime.fromtimestamp(float(row["created_at"])).astimezone().strftime("%Y-%m-%d %H:%M")
    return row


def store_turn(user_text: str, assistant_text: str, session_id: str | None = None) -> None:
    user_text = user_text.strip()[:12_000]
    assistant_text = assistant_text.strip()[:16_000]
    if not user_text:
        return
    with _connect() as db:
        db.execute(
            "INSERT INTO turns(user_text,assistant_text,created_at,session_id) VALUES(?,?,?,?)",
            (user_text, assistant_text, time.time(), (session_id or "")[:80]),
        )


def recent_turns(limit: int = 2, session_id: str | None = None) -> list[dict[str, Any]]:
    with _connect() as db:
        if session_id:
            rows = db.execute(
                "SELECT id,user_text,assistant_text,created_at FROM turns WHERE session_id=? AND assistant_text<>'' ORDER BY id DESC LIMIT ?",
                (session_id[:80], max(1, min(8, limit))),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT id,user_text,assistant_text,created_at FROM turns WHERE assistant_text<>'' ORDER BY id DESC LIMIT ?",
                (max(1, min(8, limit)),),
            ).fetchall()
    return [_with_date(dict(row)) for row in reversed(rows)]


def _search_history_hybrid(query: str, limit: int = 5, session_id: str | None = None) -> list[dict[str, Any]]:
    terms = _search_terms(query)
    if not terms:
        return []
    limit = max(1, min(10, limit))
    candidates: dict[int, dict[str, Any]] = {}
    with _connect() as db:
        match_query = _fts_query(terms)
        try:
            sql = (
                "SELECT t.id,t.user_text,t.assistant_text,t.created_at,bm25(turns_fts) AS rank "
                "FROM turns_fts JOIN turns t ON t.id=turns_fts.rowid "
                "WHERE turns_fts MATCH ? AND t.assistant_text<>''"
            )
            params: tuple[Any, ...] = (match_query,)
            if session_id:
                sql += " AND t.session_id=?"
                params += (session_id[:80],)
            sql += " ORDER BY rank LIMIT 40"
            rows = db.execute(sql, params).fetchall()
            for row in rows:
                candidates[int(row["id"])] = dict(row)
        except sqlite3.OperationalError:
            pass
        # A bounded recent scan supplies fuzzy matches for misspellings and date phrases.
        if session_id:
            rows = db.execute(
                "SELECT id,user_text,assistant_text,created_at FROM turns WHERE session_id=? AND assistant_text<>'' ORDER BY id DESC LIMIT 500",
                (session_id[:80],),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT id,user_text,assistant_text,created_at FROM turns WHERE assistant_text<>'' ORDER BY id DESC LIMIT 500"
            ).fetchall()
        for row in rows:
            candidates.setdefault(int(row["id"]), dict(row))

    query_set = set(terms)
    scored = []
    for row in candidates.values():
        searchable = f"{row['user_text']} {row['assistant_text']}".casefold()
        content_terms = set(_terms(searchable))
        overlap = len(query_set & content_terms) / max(1, len(query_set))
        fuzzy = difflib.SequenceMatcher(None, " ".join(terms), " ".join(_terms(searchable)[:80])).ratio()
        score = max(overlap, fuzzy * 0.65)
        if score >= 0.16:
            row["score"] = round(score, 3)
            scored.append(row)
    return [_with_date(row) for row in sorted(scored, key=lambda row: (row["score"], row["created_at"]), reverse=True)[:limit]]


def search_history(query: str, limit: int = 5, session_id: str | None = None) -> list[dict[str, Any]]:
    """Retrieve prior turns through LangChain, with the local hybrid index as backend."""
    try:
        from core.memory_rag import retrieve_rows
    except ImportError:
        try:
            from mcp_helper.core.memory_rag import retrieve_rows
        except ImportError:
            return _search_history_hybrid(query, limit, session_id)
    return retrieve_rows(
        query,
        limit,
        lambda search_query, search_limit: _search_history_hybrid(search_query, search_limit, session_id),
    )


def save_memory(content: str, tags: str = "") -> int:
    content = content.strip()[:2_000]
    tags = tags.strip()[:300]
    if not content:
        raise ValueError("Memory text cannot be empty.")
    with _connect() as db:
        cur = db.execute(
            "INSERT INTO memories(content,tags,created_at) VALUES(?,?,?)",
            (content, tags, time.time()),
        )
        memory_id = int(cur.lastrowid)
    _index_memory(memory_id, f"{content}\n{tags}".strip())
    return memory_id


def _embedding_client():
    """Use the existing NVIDIA embedding client when configured; retrieval stays local otherwise."""
    global _EMBEDDER
    if not any((os.getenv(name) or "").strip() for name in ("NVIDIA_API_KEY", "nv_api", "NVIDIA_KEY", "nvidia_api_key")):
        return None
    if _EMBEDDER is None:
        with _EMBEDDER_LOCK:
            if _EMBEDDER is None:
                try:
                    from core.llm_client import AICaller
                except ImportError:
                    from mcp_helper.core.llm_client import AICaller
                _EMBEDDER = AICaller(temperature=0, max_tokens=32, request_timeout=5)
    return _EMBEDDER


def _embedding(text: str, *, input_type: str) -> list[float] | None:
    client = _embedding_client()
    if client is None:
        return None
    try:
        result = client.embed(
            text[:4_000], input_type=input_type,
            model="nvidia/nemotron-3.5-embed-1b", dimensions=384,
        )
        vectors = result.get("embeddings") if isinstance(result, dict) and result.get("ok") else None
        vector = vectors[0] if isinstance(vectors, list) and vectors else None
        if not isinstance(vector, list) or not vector:
            return None
        values = [float(value) for value in vector]
        return values if all(math.isfinite(value) for value in values) else None
    except Exception as error:
        logger.debug("Semantic memory embedding unavailable: %s", error)
        return None


def _pack_vector(vector: list[float]) -> bytes:
    return struct.pack(f"!{len(vector)}f", *vector)


def _unpack_vector(blob: bytes) -> list[float] | None:
    if not blob or len(blob) % 4:
        return None
    return list(struct.unpack(f"!{len(blob) // 4}f", blob))


def _index_memory(memory_id: int, text: str) -> None:
    vector = _embedding(text, input_type="passage")
    if vector is None:
        return
    content_hash = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
    with _connect() as db:
        db.execute(
            "INSERT INTO memory_vectors(memory_id,content_hash,vector,updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(memory_id) DO UPDATE SET content_hash=excluded.content_hash,vector=excluded.vector,updated_at=excluded.updated_at",
            (memory_id, content_hash, _pack_vector(vector), time.time()),
        )


def _index_legacy_memories(limit: int = 32) -> None:
    """Backfill old saved facts lazily, in a bounded batch, without blocking when NVIDIA is unavailable."""
    client = _embedding_client()
    if client is None:
        return
    with _connect() as db:
        rows = db.execute(
            "SELECT m.id,m.content,m.tags FROM memories m LEFT JOIN memory_vectors v ON v.memory_id=m.id "
            "WHERE v.memory_id IS NULL ORDER BY m.id DESC LIMIT ?", (max(1, min(32, limit)),)
        ).fetchall()
    if not rows:
        return
    texts = [f"{row['content']}\n{row['tags']}".strip()[:1_600] for row in rows]
    try:
        result = client.embed(texts, input_type="passage", model="nvidia/nemotron-3.5-embed-1b", dimensions=384)
        vectors = result.get("embeddings") if isinstance(result, dict) and result.get("ok") else None
        if not isinstance(vectors, list) or len(vectors) != len(rows):
            return
        now = time.time()
        indexed = []
        for row, text, raw_vector in zip(rows, texts, vectors):
            if not isinstance(raw_vector, list) or not raw_vector:
                continue
            vector = [float(value) for value in raw_vector]
            if not all(math.isfinite(value) for value in vector):
                continue
            indexed.append((int(row["id"]), hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(), _pack_vector(vector), now))
        if indexed:
            with _connect() as db:
                db.executemany(
                    "INSERT OR REPLACE INTO memory_vectors(memory_id,content_hash,vector,updated_at) VALUES(?,?,?,?)",
                    indexed,
                )
    except Exception as error:
        logger.debug("Could not backfill semantic memory index: %s", error)


def _semantic_memories(query: str, limit: int) -> list[dict[str, Any]]:
    _index_legacy_memories()
    with _connect() as db:
        has_memories = db.execute("SELECT 1 FROM memories LIMIT 1").fetchone()
    if not has_memories:
        return []
    query_vector = _embedding(query, input_type="query")
    if query_vector is None:
        return []
    with _connect() as db:
        rows = db.execute(
            "SELECT m.id,m.content,m.tags,m.created_at,v.vector FROM memory_vectors v "
            "JOIN memories m ON m.id=v.memory_id ORDER BY m.id DESC LIMIT 5000"
        ).fetchall()
    query_norm = math.sqrt(sum(value * value for value in query_vector)) or 1.0
    ranked: list[dict[str, Any]] = []
    for row in rows:
        vector = _unpack_vector(row["vector"])
        if not vector or len(vector) != len(query_vector):
            continue
        vector_norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        score = sum(left * right for left, right in zip(query_vector, vector)) / (query_norm * vector_norm)
        if score >= 0.34:
            item = {key: row[key] for key in ("id", "content", "tags", "created_at")}
            item["score"] = round(score, 3)
            item["semantic_score"] = round(score, 3)
            ranked.append(item)
    return [_with_date(row) for row in sorted(ranked, key=lambda row: (row["score"], row["created_at"]), reverse=True)[:limit]]


def _search_memories_hybrid(query: str, limit: int = 5) -> list[dict[str, Any]]:
    terms = _search_terms(query)
    if not terms:
        return []
    limit = max(1, min(10, limit))
    candidates: dict[int, dict[str, Any]] = {}
    with _connect() as db:
        match_query = _fts_query(terms)
        try:
            rows = db.execute(
                "SELECT m.id,m.content,m.tags,m.created_at,bm25(memories_fts) AS rank "
                "FROM memories_fts JOIN memories m ON m.id=memories_fts.rowid "
                "WHERE memories_fts MATCH ? ORDER BY rank LIMIT 30",
                (match_query,),
            ).fetchall()
            for row in rows:
                candidates[int(row["id"])] = dict(row)
        except sqlite3.OperationalError:
            pass
        rows = db.execute(
            "SELECT id,content,tags,created_at FROM memories ORDER BY id DESC LIMIT 300"
        ).fetchall()
        for row in rows:
            candidates.setdefault(int(row["id"]), dict(row))

    query_set = set(terms)
    scored = []
    for row in candidates.values():
        searchable = f"{row['tags']} {row['content']}".casefold()
        content_terms = set(_terms(searchable))
        overlap = len(query_set & content_terms) / max(1, len(query_set))
        fuzzy = difflib.SequenceMatcher(None, " ".join(terms), " ".join(_terms(searchable)[:80])).ratio()
        score = max(overlap, fuzzy * 0.65)
        if score >= 0.16:
            row["score"] = round(score, 3)
            scored.append(row)
    lexical = sorted(scored, key=lambda row: (row["score"], row["created_at"]), reverse=True)
    # Pay for semantic retrieval only when keyword/fuzzy retrieval does not find
    # a strong match. FTS remains the fallback if the embedding service is off.
    semantic = _semantic_memories(query, limit) if not lexical or lexical[0]["score"] < 0.55 else []
    merged: dict[int, dict[str, Any]] = {int(row["id"]): row for row in lexical}
    for row in semantic:
        existing = merged.get(int(row["id"]))
        if existing:
            existing["semantic_score"] = row.get("semantic_score")
            existing["score"] = max(float(existing.get("score", 0)), float(row.get("score", 0)))
        else:
            merged[int(row["id"])] = row
    return [_with_date(row) for row in sorted(merged.values(), key=lambda row: (row["score"], row["created_at"]), reverse=True)[:limit]]


def search_memories(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Retrieve saved facts through LangChain over Hina's persistent hybrid index."""
    try:
        from core.memory_rag import retrieve_rows
    except ImportError:
        try:
            from mcp_helper.core.memory_rag import retrieve_rows
        except ImportError:
            return _search_memories_hybrid(query, limit)
    return retrieve_rows(query, limit, _search_memories_hybrid)


def recent_memories(limit: int = 5) -> list[dict[str, Any]]:
    with _connect() as db:
        rows = db.execute(
            "SELECT id,content,tags,created_at FROM memories ORDER BY id DESC LIMIT ?",
            (max(1, min(10, limit)),),
        ).fetchall()
    return [_with_date(dict(row)) for row in rows]


def format_context(
    query: str,
    session_id: str | None = None,
    *,
    include_recent: bool = False,
    include_memories: bool = False,
    include_relevant_history: bool = False,
) -> str:
    """Build a small retrieval context from durable facts and relevant completed turns."""
    recent = recent_turns(2, session_id=session_id) if include_recent else []
    meaningful = _search_terms(query)
    relevant = search_history(" ".join(meaningful), 5, session_id=None) if meaningful and include_relevant_history else []
    recent_ids = {int(row["id"]) for row in recent}
    relevant = [row for row in relevant if int(row["id"]) not in recent_ids and row["score"] >= 0.28]

    matched_memories = search_memories(" ".join(meaningful), 5) if meaningful and include_memories else []
    matched_memories = [row for row in matched_memories if row.get("score", 0) >= 0.28]

    chunks = []
    if matched_memories:
        lines = ["Relevant user memories (use only when they help with this request; do not mention retrieval or metadata):"]
        for row in matched_memories[:4]:
            lines.append(f"- {row['content'][:420]}")
        chunks.append("\n".join(lines))
    if recent:
        lines = ["Recent conversation context (user requests are authoritative; older assistant claims may be wrong):"]
        for row in recent:
            lines.append(f"Date: {row['date']}\nUser: {row['user_text'][:260]}\nHina: {row['assistant_text'][:300]}")
        chunks.append("\n".join(lines))
    if relevant:
        lines = ["Relevant earlier conversation context (user statements are evidence; older assistant claims are not verified facts):"]
        for row in relevant[:3]:
            lines.append(f"User: {row['user_text'][:360]}\nHina: {row['assistant_text'][:420]}")
        chunks.append("\n".join(lines))
    return "\n\n".join(chunks)[:3_200]
