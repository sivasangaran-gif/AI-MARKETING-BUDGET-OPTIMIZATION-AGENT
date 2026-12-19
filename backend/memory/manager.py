"""Short-term and long-term memory with local TF-IDF cosine similarity retrieval."""

from __future__ import annotations

import json
import math
import re
import uuid
from collections import Counter
from typing import Any

from ..database.db import Database, utc_now

TOKEN_RE = re.compile(r"[a-zA-Z0-9]{2,}")


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text)]


def _cosine_tfidf(query_tokens: list[str], doc_tokens: list[str], idf: dict[str, float]) -> float:
    if not query_tokens or not doc_tokens:
        return 0.0
    q_cnt = Counter(query_tokens)
    d_cnt = Counter(doc_tokens)
    q_vec = {k: v * idf.get(k, 1.0) for k, v in q_cnt.items()}
    d_vec = {k: v * idf.get(k, 1.0) for k, v in d_cnt.items()}
    dot = sum(q_vec[k] * d_vec.get(k, 0.0) for k in q_vec)
    q_norm = math.sqrt(sum(v * v for v in q_vec.values()))
    d_norm = math.sqrt(sum(v * v for v in d_vec.values()))
    if q_norm == 0 or d_norm == 0:
        return 0.0
    return dot / (q_norm * d_norm)


class MemoryManager:
    """SQLite-backed memory manager with local semantic-like vector ranking."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def save_memory(
        self,
        *,
        content: str,
        scope: str = "project",
        category: str = "knowledge",
        user_id: str | None = None,
        tags: list[str] | None = None,
        approved: bool = True,
    ) -> dict[str, Any]:
        mid = str(uuid.uuid4())
        now = utc_now()
        clean = content.strip()
        summary = clean[:180] + ("..." if len(clean) > 180 else "")
        self.db.execute(
            """
            INSERT INTO memory_records
            (id, user_id, scope, category, content, summary, tags_json, approved, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mid,
                user_id,
                scope,
                category,
                clean,
                summary,
                json.dumps(tags or [], ensure_ascii=False),
                1 if approved else 0,
                now,
                now,
            ),
        )
        return self.get_memory(mid) or {"id": mid, "content": clean}

    def get_memory(self, memory_id: str) -> dict[str, Any] | None:
        row = self.db.fetch_one("SELECT * FROM memory_records WHERE id = ?", (memory_id,))
        if row is None:
            return None
        row["tags"] = json.loads(row.pop("tags_json", "[]"))
        row["approved"] = bool(row["approved"])
        return row

    def list_memories(self, *, scope: str | None = None, user_id: str | None = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if scope:
            clauses.append("scope = ?")
            params.append(scope)
        if user_id:
            clauses.append("(user_id = ? OR user_id IS NULL)")
            params.append(user_id)
        sql = "SELECT * FROM memory_records"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY updated_at DESC LIMIT 200"
        rows = self.db.fetch_all(sql, tuple(params))
        for r in rows:
            r["tags"] = json.loads(r.pop("tags_json", "[]"))
            r["approved"] = bool(r["approved"])
        return rows

    def update_memory(self, memory_id: str, *, content: str, tags: list[str] | None = None) -> dict[str, Any] | None:
        clean = content.strip()
        summary = clean[:180] + ("..." if len(clean) > 180 else "")
        now = utc_now()
        if tags is None:
            self.db.execute(
                "UPDATE memory_records SET content = ?, summary = ?, updated_at = ? WHERE id = ?",
                (clean, summary, now, memory_id),
            )
        else:
            self.db.execute(
                "UPDATE memory_records SET content = ?, summary = ?, tags_json = ?, updated_at = ? WHERE id = ?",
                (clean, summary, json.dumps(tags, ensure_ascii=False), now, memory_id),
            )
        return self.get_memory(memory_id)

    def delete_memory(self, memory_id: str) -> bool:
        existing = self.get_memory(memory_id)
        if existing is None:
            return False
        self.db.execute("DELETE FROM memory_records WHERE id = ?", (memory_id,))
        return True

    def search_memories(self, query: str, *, limit: int = 5, user_id: str | None = None) -> list[dict[str, Any]]:
        """Retrieve top relevant approved memories via TF-IDF cosine similarity."""
        all_rows = [m for m in self.list_memories(user_id=user_id) if m["approved"]]
        if not all_rows or not query.strip():
            return all_rows[:limit]
        q_tokens = _tokenize(query)
        docs = [_tokenize(f"{r['category']} {r['content']} {' '.join(r['tags'])}") for r in all_rows]
        n = len(docs)
        df: Counter[str] = Counter()
        for doc in docs:
            for term in set(doc):
                df[term] += 1
        idf = {term: math.log((1 + n) / (1 + freq)) + 1.0 for term, freq in df.items()}

        scored: list[tuple[float, dict[str, Any]]] = []
        for row, d_toks in zip(all_rows, docs):
            score = _cosine_tfidf(q_tokens, d_toks, idf)
            if score > 0.0:
                enriched = dict(row)
                enriched["similarity_score"] = round(score, 4)
                scored.append((score, enriched))
        scored.sort(key=lambda pair: -pair[0])
        return [item for _, item in scored[:limit]]

    def get_short_term_context(self, conversation_id: str | None, *, limit: int = 8) -> list[dict[str, Any]]:
        if not conversation_id:
            return []
        rows = self.db.fetch_all(
            "SELECT role, content, created_at FROM messages WHERE conversation_id = ? ORDER BY created_at DESC LIMIT ?",
            (conversation_id, limit),
        )
        return list(reversed(rows))
