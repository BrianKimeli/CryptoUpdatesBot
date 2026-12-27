"""Async RSS news aggregator with pre-AI SQLite deduplication."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from dataclasses import dataclass

import feedparser
import httpx

from crypto_agent.storage import StateStore

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


@dataclass(slots=True)
class NewsItem:
    title: str
    url: str
    source: str
    published: str
    summary: str


def _strip_html(text: str, max_len: int = 280) -> str:
    if not text:
        return ""
    unescaped = html.unescape(text)
    stripped = _TAG_RE.sub(" ", unescaped)
    compact = _WS_RE.sub(" ", stripped).strip()
    if len(compact) > max_len:
        return compact[: max_len - 3].rstrip() + "..."
    return compact


async def _fetch_feed(
    client: httpx.AsyncClient, source: str, feed_url: str
) -> list[NewsItem]:
    try:
        resp = await client.get(feed_url, follow_redirects=True)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.text)
    except Exception as exc:
        logger.warning("RSS feed %s failed: %s", source, exc)
        return []

    items: list[NewsItem] = []
    for entry in parsed.entries[:10]:
        title = _strip_html(str(entry.get("title", "")), max_len=180)
        url = str(entry.get("link", "")).strip()
        if not title or not url:
            continue
        published = str(entry.get("published", entry.get("updated", "")))
        summary = _strip_html(str(entry.get("summary", entry.get("description", ""))), max_len=280)
        items.append(
            NewsItem(
                title=title,
                url=url,
                source=source,
                published=published,
                summary=summary,
            )
        )
    return items


async def fetch_unseen_news(
    store: StateStore,
    feeds: list[tuple[str, str]],
    limit: int = 5,
) -> list[NewsItem]:
    """Fetch RSS feeds concurrently, dedupe before Gemini, and return top unseen items."""
    headers = {"User-Agent": "crypto-agent/1.0 (+https://github.com)"}
    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        results = await asyncio.gather(
            *(_fetch_feed(client, source, url) for source, url in feeds),
            return_exceptions=False,
        )

    # Interleave across sources so a single feed doesn't dominate
    unseen: list[NewsItem] = []
    seen_batch_titles: list[str] = []
    max_depth = max((len(r) for r in results), default=0)

    for idx in range(max_depth):
        for feed_items in results:
            if idx >= len(feed_items):
                continue
            item = feed_items[idx]
            if store.is_article_seen(item.url, item.title):
                continue
            title_lower = item.title.lower()
            if title_lower in seen_batch_titles:
                continue
            seen_batch_titles.append(title_lower)
            unseen.append(item)
            if len(unseen) >= limit:
                return unseen

    return unseen
