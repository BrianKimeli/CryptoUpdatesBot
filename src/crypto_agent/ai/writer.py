"""Single-call structured post generator using google-genai Interactions API."""

from __future__ import annotations

import logging
import time
from typing import Any

from google import genai
from pydantic import BaseModel, Field

from crypto_agent.config import Settings
from crypto_agent.sources.market import MarketSnapshot
from crypto_agent.sources.news import NewsItem
from crypto_agent.storage import StateStore

logger = logging.getLogger(__name__)

MODE_INSTRUCTIONS: dict[str, str] = {
    "morning": (
        "Write a crisp Morning Market Brief covering overnight price action, "
        "sentiment shift, and what traders should watch today."
    ),
    "news": (
        "Write a focused News Radar deep dive explaining the single most important "
        "story below and why it matters for crypto markets."
    ),
    "evening": (
        "Write a concise Evening Recap summarizing the day's key moves, "
        "narrative takeaway, and momentum heading into the next session."
    ),
}

SYSTEM_PROMPT = (
    "You are an institutional-grade crypto market analyst writing for a Telegram channel. "
    "Be sharp, factual, balanced, and concise. Never invent prices, percentages, or news facts "
    "beyond the context provided. Never give financial advice or promise returns. "
    "Use only plain text or Telegram-safe HTML tags (<b>, <i>) inside 'summary'. "
    "Do not include raw URLs in 'summary' or 'key_takeaways'."
)


class CryptoPost(BaseModel):
    """Structured JSON output returned by Gemini in a single API call."""

    headline: str = Field(description="Punchy 6-12 word headline without emojis.")
    summary: str = Field(
        description="2-3 concise paragraphs in Telegram-safe HTML (<b>, <i> only). Under 550 chars."
    )
    key_takeaways: list[str] = Field(
        min_length=2,
        max_length=3,
        description="2-3 short, actionable market takeaways without URLs.",
    )
    primary_topic: str = Field(description="Main asset or theme, e.g. Bitcoin, DeFi, Regulation.")
    card_subtitle: str = Field(description="Short 5-8 word subtitle for the visual market card.")


def _extract_token_usage(interaction: Any) -> tuple[int, int]:
    """Safely read input/output token counts from an Interaction response."""
    usage = getattr(interaction, "usage", None)
    if usage is None:
        return (0, 0)

    input_tokens = (
        getattr(usage, "total_input_tokens", None)
        or getattr(usage, "input_tokens", None)
        or 0
    )
    output_tokens = (
        getattr(usage, "total_output_tokens", None)
        or getattr(usage, "output_tokens", None)
        or 0
    )
    try:
        return (int(input_tokens), int(output_tokens))
    except (TypeError, ValueError):
        return (0, 0)


def build_prompt(
    mode: str,
    market: MarketSnapshot,
    news_items: list[NewsItem],
    recent_topics: list[str],
) -> str:
    """Build a compact prompt from pre-fetched market and news context."""
    mode_desc = MODE_INSTRUCTIONS.get(mode, MODE_INSTRUCTIONS["news"])
    lines = [
        f"Task: {mode_desc}",
        "",
        "Live Market Snapshot:",
        market.format_compact_summary(),
    ]

    if news_items:
        lines.append("")
        lines.append("Unseen News Candidates (use only facts present here):")
        for idx, item in enumerate(news_items, start=1):
            lines.append(f"{idx}. [{item.source}] {item.title}")
            if item.summary:
                lines.append(f"   Context: {item.summary}")

    if recent_topics:
        lines.append("")
        lines.append(
            f"Avoid repeating these recently covered primary topics if possible: {', '.join(recent_topics)}"
        )

    return "\n".join(lines)


def generate_post(
    mode: str,
    market: MarketSnapshot,
    news_items: list[NewsItem],
    recent_topics: list[str],
    settings: Settings,
    store: StateStore,
    client: Any | None = None,
) -> CryptoPost | None:
    """Generate a single structured post via Gemini Interactions API.

    Returns None (without raising) when the API key is missing or daily budget is exhausted.
    """
    if not settings.gemini_api_key and client is None:
        logger.info("GEMINI_API_KEY not configured; falling back to zero-token pulse.")
        return None

    if not store.can_call_gemini(settings.max_daily_gemini_calls):
        logger.warning(
            "Daily Gemini call limit reached (%d); falling back to zero-token pulse.",
            settings.max_daily_gemini_calls,
        )
        return None

    ai_client = client if client is not None else genai.Client(api_key=settings.gemini_api_key)
    prompt = build_prompt(mode, market, news_items, recent_topics)
    schema = CryptoPost.model_json_schema()

    last_error: Exception | None = None
    for attempt in range(3):
        try:
            interaction = ai_client.interactions.create(
                model=settings.gemini_model,
                store=False,
                system_instruction=SYSTEM_PROMPT,
                input=prompt,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": schema,
                },
                generation_config={
                    "temperature": 0.6,
                    "max_output_tokens": 700,
                },
            )
            in_tok, out_tok = _extract_token_usage(interaction)
            store.record_gemini_usage(input_tokens=in_tok, output_tokens=out_tok)

            raw_text = (getattr(interaction, "output_text", None) or "").strip()
            if not raw_text:
                raise ValueError("Empty output_text returned from Gemini.")

            return CryptoPost.model_validate_json(raw_text)
        except Exception as exc:
            last_error = exc
            if attempt >= 2:
                break
            backoff = 2 ** (attempt + 1)
            logger.warning("Gemini attempt %d failed (%s). Retrying in %ds...", attempt + 1, exc, backoff)
            time.sleep(backoff)

    logger.error("Gemini generation failed after retries: %s", last_error)
    return None
