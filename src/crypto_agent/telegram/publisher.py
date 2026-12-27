"""Lightweight async Telegram publisher with HTML formatting and inline CTA buttons."""

from __future__ import annotations

import html
import json
import logging
import re
from pathlib import Path

import httpx

from crypto_agent.ai.writer import CryptoPost
from crypto_agent.config import Settings
from crypto_agent.sources.market import MarketSnapshot
from crypto_agent.sources.news import NewsItem

logger = logging.getLogger(__name__)

TELEGRAM_CAPTION_LIMIT = 1024
_ALLOWED_TAG_RE = re.compile(r"&lt;(/?(?:b|i))&gt;", re.IGNORECASE)
_ANY_TAG_RE = re.compile(r"<[^>]+>")


def _sanitize_summary_html(text: str) -> str:
    """Escape everything except Telegram-safe <b> and <i> tags."""
    escaped = html.escape(text or "")
    return _ALLOWED_TAG_RE.sub(r"<\1>", escaped)


def _strip_tags(text: str) -> str:
    return _ANY_TAG_RE.sub("", text or "")


def _format_coin_line(market: MarketSnapshot) -> str:
    parts: list[str] = []
    for coin in market.coins[:4]:
        sign = "+" if coin.change_24h_pct >= 0 else ""
        price = f"${coin.price_usd:,.0f}" if coin.price_usd >= 1000 else f"${coin.price_usd:,.2f}"
        parts.append(f"<b>{html.escape(coin.symbol.upper())}</b> {price} ({sign}{coin.change_24h_pct:.1f}%)")
    return " • ".join(parts)


def format_pulse_html(market: MarketSnapshot, channel_handle: str) -> str:
    """Format a zero-token Market Pulse message in Telegram HTML."""
    lines = [
        f"<b>📊 MARKET PULSE — {html.escape(channel_handle)}</b>",
        "",
    ]
    if market.coins:
        for coin in market.coins:
            arrow = "🟢" if coin.change_24h_pct >= 0 else "🔴"
            sign = "+" if coin.change_24h_pct >= 0 else ""
            price = f"${coin.price_usd:,.2f}" if coin.price_usd >= 1 else f"${coin.price_usd:,.4f}"
            lines.append(f"{arrow} <b>{html.escape(coin.symbol.upper())}</b>: {price}  ({sign}{coin.change_24h_pct:.2f}%)")
    else:
        lines.append("Live price feed temporarily unavailable.")

    if market.fear_greed is not None:
        fg = market.fear_greed
        delta_txt = ""
        if fg.delta != 0:
            dsign = "+" if fg.delta > 0 else ""
            delta_txt = f" ({dsign}{fg.delta} vs yesterday)"
        lines.extend(
            [
                "",
                f"🧭 <b>Fear &amp; Greed:</b> {fg.value}/100 ({html.escape(fg.classification)}){html.escape(delta_txt)}",
            ]
        )

    lines.extend(["", "<i>Not financial advice.</i>"])
    return "\n".join(lines)


def format_ai_post_html(
    post: CryptoPost,
    market: MarketSnapshot,
    source_items: list[NewsItem],
    mode: str,
) -> str:
    """Format an AI-generated CryptoPost cleanly for Telegram photo caption (<= 1024 chars)."""
    badge = {
        "morning": "MORNING BRIEF",
        "news": "NEWS RADAR",
        "evening": "EVENING RECAP",
    }.get(mode.lower(), "MARKET UPDATE")

    header = f"<b>{badge}: {html.escape(post.headline)}</b>"
    summary = _sanitize_summary_html(post.summary)
    takeaways = "\n".join(f"• {html.escape(t)}" for t in post.key_takeaways)
    ticker = _format_coin_line(market)

    footer_parts: list[str] = []
    if source_items:
        footer_parts.append(f"<b>Source:</b> {html.escape(source_items[0].source)}")
    footer_parts.append("<i>Not financial advice.</i>")
    footer = "\n".join(footer_parts)

    blocks = [header, "", summary]
    if takeaways:
        blocks.extend(["", "<b>Key Takeaways</b>", takeaways])
    if ticker:
        blocks.extend(["", ticker])
    blocks.extend(["", footer])

    text = "\n".join(blocks)
    if len(text) <= TELEGRAM_CAPTION_LIMIT - 24:
        return text

    # Compact fallback without breaking HTML tags
    plain_summary = html.escape(_strip_tags(post.summary)[:320].rstrip() + "...")
    compact = "\n".join([header, "", plain_summary, "", footer])
    if len(compact) <= TELEGRAM_CAPTION_LIMIT - 24:
        return compact
    return compact[: TELEGRAM_CAPTION_LIMIT - 27].rstrip() + "..."


def build_reply_markup(settings: Settings, primary_source: NewsItem | None) -> dict | None:
    """Build Telegram inline keyboard with optional source + monetization CTA buttons."""
    rows: list[list[dict[str, str]]] = []
    if primary_source and primary_source.url.startswith(("http://", "https://")):
        rows.append([{"text": f"📰 Read on {primary_source.source}", "url": primary_source.url}])

    cta_row: list[dict[str, str]] = []
    if settings.cta_label and settings.cta_url.startswith(("http://", "https://")):
        cta_row.append({"text": settings.cta_label, "url": settings.cta_url})
    if settings.cta2_label and settings.cta2_url.startswith(("http://", "https://")):
        cta_row.append({"text": settings.cta2_label, "url": settings.cta2_url})
    if cta_row:
        rows.append(cta_row)

    return {"inline_keyboard": rows} if rows else None


async def publish_post(
    settings: Settings,
    html_text: str,
    image_path: Path | None,
    reply_markup: dict | None,
    dry_run: bool = False,
) -> str | None:
    """Send post to Telegram channel (or write preview artifacts when dry_run=True)."""
    if dry_run or settings.dry_run:
        settings.output_dir.mkdir(parents=True, exist_ok=True)
        preview_path = settings.output_dir / "last_post.html"
        preview_path.write_text(html_text, encoding="utf-8")
        logger.info("DRY RUN — Saved HTML preview to %s", preview_path)
        if image_path:
            logger.info("DRY RUN — Card image saved to %s", image_path)
        return "dry-run"

    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set. Use --dry-run to preview locally.")

    base_url = f"https://api.telegram.org/bot{settings.telegram_bot_token}"
    async with httpx.AsyncClient(timeout=30.0) as client:
        if image_path and image_path.exists() and len(html_text) <= TELEGRAM_CAPTION_LIMIT:
            data: dict[str, str] = {
                "chat_id": settings.telegram_channel_id,
                "caption": html_text,
                "parse_mode": "HTML",
            }
            if reply_markup:
                data["reply_markup"] = json.dumps(reply_markup)
            with image_path.open("rb") as fh:
                files = {"photo": (image_path.name, fh, "image/png")}
                resp = await client.post(f"{base_url}/sendPhoto", data=data, files=files)
        else:
            payload: dict[str, object] = {
                "chat_id": settings.telegram_channel_id,
                "text": html_text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
            if reply_markup:
                payload["reply_markup"] = reply_markup
            resp = await client.post(f"{base_url}/sendMessage", json=payload)

        resp.raise_for_status()
        body = resp.json()
        if not body.get("ok"):
            raise RuntimeError(f"Telegram API error: {body}")
        msg_id = body.get("result", {}).get("message_id")
        return str(msg_id) if msg_id is not None else None
