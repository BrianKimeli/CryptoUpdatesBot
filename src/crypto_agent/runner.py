"""CLI entry point for scheduled and manual Crypto Intelligence Agent runs."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging

from crypto_agent.ai.writer import generate_post
from crypto_agent.config import RSS_FEEDS, TRACKED_COINS, Settings
from crypto_agent.sources.market import fetch_market_snapshot
from crypto_agent.sources.news import fetch_article_image_bytes, fetch_unseen_news
from crypto_agent.storage import StateStore
from crypto_agent.telegram.publisher import (
    build_reply_markup,
    format_ai_post_html,
    format_pulse_html,
    publish_post,
)
from crypto_agent.visuals.card import render_market_card

logging.basicConfig(format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


async def run_mode(mode: str, dry_run: bool, settings: Settings, store: StateStore) -> None:
    """Execute one agent cycle (pulse = 0 tokens; morning/news/evening = <= 1 Gemini call)."""
    market = await fetch_market_snapshot(TRACKED_COINS)
    card_path = settings.output_dir / "market_card.png"

    effective_mode = mode
    post = None
    news_items = []

    if mode != "pulse":
        news_items = await fetch_unseen_news(store, RSS_FEEDS, limit=5)
        recent_topics = store.recent_topics(limit=5)
        post = generate_post(
            mode=mode,
            market=market,
            news_items=news_items,
            recent_topics=recent_topics,
            settings=settings,
            store=store,
        )
        if post is None:
            logger.info("Falling back to zero-token Market Pulse mode.")
            effective_mode = "pulse"

    if effective_mode == "pulse" or post is None:
        mover = market.top_mover()
        if mover is not None:
            sign = "+" if mover.change_24h_pct >= 0 else ""
            headline = f"{mover.symbol} Moves {sign}{mover.change_24h_pct:.2f}% in 24h"
            big_stat = f"{mover.symbol} {sign}{mover.change_24h_pct:.1f}%"
        else:
            headline = "Live Crypto Market Check"
            big_stat = "LIVE"

        render_market_card(
            market=market,
            mode="pulse",
            headline=headline,
            big_stat=big_stat,
            channel_handle=settings.telegram_channel_id,
            output_path=card_path,
        )
        html_text = format_pulse_html(market, settings.telegram_channel_id)
        reply_markup = build_reply_markup(settings, primary_source=None)
        msg_id = await publish_post(settings, html_text, card_path, reply_markup, dry_run=dry_run)
        store.record_post(mode="pulse", topic="market_snapshot", title=headline, telegram_message_id=msg_id)
        logger.info("Published pulse post (message_id=%s, gemini_calls=0).", msg_id)
        return

    primary_source = None
    if news_items:
        idx = max(0, min(len(news_items) - 1, post.source_index - 1))
        primary_source = news_items[idx]
    article_image_bytes = None
    if mode == "news" and primary_source is not None:
        article_image_bytes = await fetch_article_image_bytes(primary_source)
        logger.info(
            "News cover photo %s for %s.",
            "loaded" if article_image_bytes else "unavailable (using editorial fallback)",
            primary_source.source,
        )

    render_market_card(
        market=market,
        mode=mode,
        headline=post.headline,
        big_stat=post.big_stat,
        source_name=primary_source.source if primary_source else "",
        channel_handle=settings.telegram_channel_id,
        output_path=card_path,
        article_image_bytes=article_image_bytes,
    )
    ordered_sources = [primary_source] if primary_source is not None else []
    html_text = format_ai_post_html(post, market, ordered_sources, mode)
    reply_markup = build_reply_markup(settings, primary_source=primary_source)
    msg_id = await publish_post(settings, html_text, card_path, reply_markup, dry_run=dry_run)

    for item in news_items[:3]:
        store.mark_article_seen(item.url, item.title, item.source)
    store.record_post(mode=mode, topic=post.primary_topic, title=post.headline, telegram_message_id=msg_id)
    logger.info("Published %s post (message_id=%s, topic=%s).", mode, msg_id, post.primary_topic)


def main() -> None:
    parser = argparse.ArgumentParser(description="Crypto Market Intelligence Telegram Agent")
    parser.add_argument(
        "--mode",
        choices=["pulse", "morning", "news", "evening"],
        default="pulse",
        help="Execution mode ('pulse' uses 0 Gemini calls).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate card and HTML preview locally without posting to Telegram.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Print daily token budget, seen articles count, and recent posts.",
    )
    args = parser.parse_args()

    settings = Settings()
    store = StateStore(settings.state_db_path)

    if args.status:
        summary = store.get_status_summary(settings.max_daily_gemini_calls)
        print(json.dumps(summary, indent=2))
        return

    asyncio.run(run_mode(args.mode, args.dry_run, settings, store))


if __name__ == "__main__":
    main()
