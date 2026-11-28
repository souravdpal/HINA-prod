"""Durable local conversation memory with FTS5 plus a fuzzy ranking fallback."""

from __future__ import annotations

import difflib
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

HISTORY_DB = Path(__file__).resolve().parents[1] / "data" / "conversation_history.sqlite3"
_TOKEN_RE = re.compile(r"[\w'-]{2,}", re.UNICODE)


def _connect() -> sqlite3.Connection:
    HISTORY_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(HISTORY_DB, timeout=8)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS turns (
        id INTEGER PRIMARY KEY, user_text TEXT NOT NULL, assistant_text TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS memories (
        id INTEGER PRIMARY KEY, content TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL)""")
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
    return list(dict.fromkeys(token.casefold() for token in _TOKEN_RE.findall(query)))[:16]


def _with_date(row: dict[str, Any]) -> dict[str, Any]:
    row["date"] = datetime.fromtimestamp(float(row["created_at"])).astimezone().strftime("%Y-%m-%d %H:%M")
    return row


def store_turn(user_text: str, assistant_text: str) -> None:
    user_text = user_text.strip()[:12_000]
    assistant_text = assistant_text.strip()[:16_000]
    if not user_text:
        return
    with _connect() as db:
        db.execute(
            "INSERT INTO turns(user_text,assistant_text,created_at) VALUES(?,?,?)",
            (user_text, assistant_text, time.time()),
        )


def recent_turns(limit: int = 2) -> list[dict[str, Any]]:
    with _connect() as db:
        rows = db.execute(
            "SELECT id,user_text,assistant_text,created_at FROM turns ORDER BY id DESC LIMIT ?",
            (max(1, min(4, limit)),),
        ).fetchall()
    return [_with_date(dict(row)) for row in reversed(rows)]


def search_history(query: str, limit: int = 5) -> list[dict[str, Any]]:
    terms = _terms(query)
    if not terms:
        return []
    limit = max(1, min(10, limit))
    candidates: dict[int, dict[str, Any]] = {}
    with _connect() as db:
        match_query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
        try:
            rows = db.execute(
                "SELECT t.id,t.user_text,t.assistant_text,t.created_at,bm25(turns_fts) AS rank "
                "FROM turns_fts JOIN turns t ON t.id=turns_fts.rowid "
                "WHERE turns_fts MATCH ? ORDER BY rank LIMIT 40", (match_query,),
            ).fetchall()
            for row in rows:
                candidates[int(row["id"])] = dict(row)
        except sqlite3.OperationalError:
            pass
        # A bounded recent scan supplies fuzzy matches for misspellings and date phrases.
        rows = db.execute(
            "SELECT id,user_text,assistant_text,created_at FROM turns ORDER BY id DESC LIMIT 500"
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


def save_memory(content: str, tags: str = "") -> int:
    content = content.strip()[:2_000]
    if not content:
        raise ValueError("Memory text cannot be empty.")
    with _connect() as db:
        cur = db.execute(
            "INSERT INTO memories(content,tags,created_at) VALUES(?,?,?)",
            (content, tags.strip()[:300], time.time()),
        )
        return int(cur.lastrowid)


def search_memories(query: str, limit: int = 5) -> list[dict[str, Any]]:
    terms = _terms(query)
    if not terms:
        return []
    with _connect() as db:
        try:
            rows = db.execute(
                "SELECT m.id,m.content,m.tags,m.created_at,bm25(memories_fts) AS rank "
                "FROM memories_fts JOIN memories m ON m.id=memories_fts.rowid "
                "WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?",
                (" OR ".join('"' + term + '"' for term in terms), max(1, min(10, limit))),
            ).fetchall()
            return [_with_date(dict(row)) for row in rows]
        except sqlite3.OperationalError:
            return []


def format_context(query: str) -> str:
    recent = recent_turns(2)
    relevant = search_history(query, 3) if len(_terms(query)) >= 2 else []
    recent_ids = {int(row["id"]) for row in recent}
    relevant = [row for row in relevant if int(row["id"]) not in recent_ids and row["score"] >= 0.28]
    chunks = []
    if recent:
        lines = ["Recent conversations (newest two):"]
        for row in recent:
            lines.append(f"Date: {row['date']}\nUser: {row['user_text'][:260]}\nHina: {row['assistant_text'][:300]}")
        chunks.append("\n".join(lines))
    if relevant:
        lines = ["Relevant older conversations (retrieved by keyword and fuzzy match):"]
        for row in relevant[:2]:
            lines.append(f"Date: {row['date']}\nUser: {row['user_text'][:240]}\nHina: {row['assistant_text'][:260]}")
        chunks.append("\n".join(lines))
    return "\n\n".join(chunks)[:1_800]
