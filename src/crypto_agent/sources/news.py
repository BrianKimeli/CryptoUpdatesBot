"""Async RSS news aggregator with cover-image extraction and pre-AI SQLite dedupe."""

from __future__ import annotations

import asyncio
import html
import io
import logging
import re
from dataclasses import dataclass

import feedparser
import httpx
from PIL import Image

from crypto_agent.storage import StateStore

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_IMG_SRC_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)
_OG_IMAGE_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_OG_IMAGE_ALT_RE = re.compile(
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\']',
    re.IGNORECASE,
)

MAX_IMAGE_BYTES = 5 * 1024 * 1024


@dataclass(slots=True)
class NewsItem:
    title: str
    url: str
    source: str
    published: str
    summary: str
    image_url: str = ""


def _strip_html(text: str, max_len: int = 280) -> str:
    if not text:
        return ""
    unescaped = html.unescape(text)
    stripped = _TAG_RE.sub(" ", unescaped)
    compact = _WS_RE.sub(" ", stripped).strip()
    if len(compact) > max_len:
        return compact[: max_len - 3].rstrip() + "..."
    return compact


def _extract_rss_image_url(entry: object, raw_summary: str) -> str:
    """Pull a candidate article cover image URL from common RSS extensions."""
    get = getattr(entry, "get", lambda _k, default=None: default)

    media_content = get("media_content") or []
    if isinstance(media_content, list):
        for mc in media_content:
            if isinstance(mc, dict):
                url = str(mc.get("url", "")).strip()
                mtype = str(mc.get("type", "")).lower()
                if url.startswith(("http://", "https://")) and (not mtype or mtype.startswith("image/")):
                    return url

    media_thumb = get("media_thumbnail") or []
    if isinstance(media_thumb, list):
        for mt in media_thumb:
            if isinstance(mt, dict):
                url = str(mt.get("url", "")).strip()
                if url.startswith(("http://", "https://")):
                    return url

    enclosures = get("enclosures") or []
    if isinstance(enclosures, list):
        for enc in enclosures:
            if isinstance(enc, dict):
                url = str(enc.get("href") or enc.get("url") or "").strip()
                etype = str(enc.get("type", "")).lower()
                if url.startswith(("http://", "https://")) and etype.startswith("image/"):
                    return url

    if raw_summary:
        match = _IMG_SRC_RE.search(raw_summary)
        if match:
            url = html.unescape(match.group(1)).strip()
            if url.startswith(("http://", "https://")):
                return url

    return ""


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
        raw_summary = str(entry.get("summary", entry.get("description", "")))
        summary = _strip_html(raw_summary, max_len=280)
        image_url = _extract_rss_image_url(entry, raw_summary)
        items.append(
            NewsItem(
                title=title,
                url=url,
                source=source,
                published=published,
                summary=summary,
                image_url=image_url,
            )
        )
    return items


async def fetch_article_image_bytes(item: NewsItem) -> bytes | None:
    """Download the real cover photo for a NewsItem (RSS image or og:image fallback)."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
        )
    }
    candidate_url = item.image_url

    try:
        async with httpx.AsyncClient(timeout=8.0, headers=headers, follow_redirects=True) as client:
            if not candidate_url and item.url.startswith(("http://", "https://")):
                page_resp = await client.get(item.url)
                if page_resp.status_code == 200 and "text/html" in page_resp.headers.get("content-type", "").lower():
                    text = page_resp.text[:150_000]
                    match = _OG_IMAGE_RE.search(text) or _OG_IMAGE_ALT_RE.search(text)
                    if match:
                        found = html.unescape(match.group(1)).strip()
                        if found.startswith(("http://", "https://")):
                            candidate_url = found

            if not candidate_url:
                return None

            img_resp = await client.get(candidate_url)
            if img_resp.status_code != 200:
                return None
            ctype = img_resp.headers.get("content-type", "").lower()
            if not ctype.startswith("image/") or "svg" in ctype:
                return None
            data = img_resp.content
            if not data or len(data) > MAX_IMAGE_BYTES:
                return None

            # Reject tiny icons/trackers so hero cards stay crisp
            with Image.open(io.BytesIO(data)) as im:
                if im.width < 400 or im.height < 220:
                    return None
            return data
    except Exception as exc:
        logger.debug("Cover image fetch skipped for %s: %s", item.source, exc)
        return None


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
