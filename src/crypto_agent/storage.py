"""Lightweight SQLite persistence for deduplication, history, and token budgeting."""

from __future__ import annotations

import difflib
import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def normalize_url(url: str) -> str:
    """Normalize a URL by stripping query/fragment noise and lowercasing host."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    clean_path = parsed.path.rstrip("/")
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", "", ""))


def hash_url(url: str) -> str:
    """Return SHA-256 hex digest of a normalized URL."""
    norm = normalize_url(url)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def normalize_title(title: str) -> str:
    """Lowercase and strip punctuation/extra spaces for fuzzy comparison."""
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", (title or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


class StateStore:
    """SQLite state store enforcing pre-AI deduplication and daily Gemini call caps."""

    def __init__(self, db_path: Path | str = Path("data/state.db")) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS seen_articles (
                    url_hash TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    title_norm TEXT NOT NULL,
                    source TEXT NOT NULL,
                    seen_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    mode TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    title TEXT NOT NULL,
                    telegram_message_id TEXT,
                    posted_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS api_usage (
                    date TEXT PRIMARY KEY,
                    gemini_calls INTEGER NOT NULL DEFAULT 0,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0
                );
                """
            )

    def is_article_seen(
        self, url: str, title: str, similarity_threshold: float = 0.65
    ) -> bool:
        """Return True if URL hash matches or title is too similar to last 100 seen items."""
        url_h = hash_url(url) if url else ""
        title_n = normalize_title(title)

        with self._connect() as conn:
            if url_h:
                row = conn.execute(
                    "SELECT 1 FROM seen_articles WHERE url_hash = ? LIMIT 1",
                    (url_h,),
                ).fetchone()
                if row is not None:
                    return True

            if title_n:
                rows = conn.execute(
                    "SELECT title_norm FROM seen_articles ORDER BY seen_at DESC LIMIT 100"
                ).fetchall()
                for r in rows:
                    existing = r["title_norm"]
                    if not existing:
                        continue
                    ratio = difflib.SequenceMatcher(None, title_n, existing).ratio()
                    if ratio >= similarity_threshold:
                        return True

        return False

    def mark_article_seen(self, url: str, title: str, source: str) -> None:
        """Persist an article fingerprint so it is never sent to Gemini again."""
        url_norm = normalize_url(url)
        url_h = hash_url(url) if url else hashlib.sha256(normalize_title(title).encode("utf-8")).hexdigest()
        title_n = normalize_title(title)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO seen_articles (url_hash, url, title_norm, source, seen_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (url_h, url_norm, title_n, source, _utc_now_iso()),
            )

    def recent_topics(self, limit: int = 5) -> list[str]:
        """Return the most recently posted topics for cooldown/variety prompting."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT topic FROM posts WHERE topic != '' ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [str(r["topic"]) for r in rows]

    def record_post(
        self,
        mode: str,
        topic: str,
        title: str,
        telegram_message_id: str | None = None,
    ) -> None:
        """Record a published post in history."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO posts (mode, topic, title, telegram_message_id, posted_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (mode, topic, title, telegram_message_id, _utc_now_iso()),
            )

    def get_today_usage(self) -> tuple[int, int, int]:
        """Return (gemini_calls, input_tokens, output_tokens) for today (UTC)."""
        today = _utc_today()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT gemini_calls, input_tokens, output_tokens
                FROM api_usage WHERE date = ?
                """,
                (today,),
            ).fetchone()
        if row is None:
            return (0, 0, 0)
        return (int(row["gemini_calls"]), int(row["input_tokens"]), int(row["output_tokens"]))

    def can_call_gemini(self, max_daily: int) -> bool:
        """Return True if today's Gemini call count is strictly below max_daily."""
        calls, _, _ = self.get_today_usage()
        return calls < max_daily

    def record_gemini_usage(self, input_tokens: int = 0, output_tokens: int = 0) -> None:
        """Increment today's Gemini call counter and accumulate token counts."""
        today = _utc_today()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO api_usage (date, gemini_calls, input_tokens, output_tokens)
                VALUES (?, 1, ?, ?)
                ON CONFLICT(date) DO UPDATE SET
                    gemini_calls = gemini_calls + 1,
                    input_tokens = input_tokens + excluded.input_tokens,
                    output_tokens = output_tokens + excluded.output_tokens
                """,
                (today, max(0, int(input_tokens)), max(0, int(output_tokens))),
            )

    def get_status_summary(self, max_daily: int) -> dict[str, Any]:
        """Return a snapshot of budget usage, seen articles, and recent posts."""
        calls, input_tokens, output_tokens = self.get_today_usage()
        with self._connect() as conn:
            seen_count = conn.execute("SELECT COUNT(*) FROM seen_articles").fetchone()[0]
            total_posts = conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
            recent = conn.execute(
                "SELECT mode, topic, title, posted_at FROM posts ORDER BY id DESC LIMIT 5"
            ).fetchall()

        return {
            "date_utc": _utc_today(),
            "gemini_calls_used": calls,
            "gemini_calls_remaining": max(0, max_daily - calls),
            "gemini_calls_limit": max_daily,
            "input_tokens_today": input_tokens,
            "output_tokens_today": output_tokens,
            "seen_articles_count": int(seen_count),
            "total_posts_count": int(total_posts),
            "recent_posts": [dict(r) for r in recent],
        }
