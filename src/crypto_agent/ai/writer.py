"""Single-call structured post generator with a sharp, human crypto-editor voice."""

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
        "Mode: Morning open. Give readers a 30-second wake-up read on what actually moved "
        "overnight and the one story worth watching today. Keep it brisk and human — no fluff."
    ),
    "news": (
        "Mode: Breaking take. Pick the single most interesting or surprising story from the list "
        "below (ignore boring corporate PR). Lead with the punchline, explain why holders should "
        "care, and drop one sharp observation."
    ),
    "evening": (
        "Mode: Evening wrap. Call out who won and who lagged today, tie it to the mood of the "
        "market in plain English, and leave readers thinking about tomorrow's setup."
    ),
}

SYSTEM_PROMPT = (
    "You are a sharp, grounded crypto editor running a fast-growing Telegram channel. "
    "Write like a smart human texting another trader — direct, punchy, curious, slightly witty, "
    "and easy to forward to a group chat.\n"
    "Rules:\n"
    "- NEVER invent prices, percentages, or facts not in the provided context.\n"
    "- NEVER give financial advice or promise returns.\n"
    "- Use short, crisp sentences and real numbers from the context.\n"
    "- BANNED AI clichés (do not use these words): amid, amidst, underscores, highlights, "
    "evolving, notable, landscape, delve, poised, navigate, testament, multifaceted, bolster, "
    "cautious optimism, key developments, shifting dynamics, persistent caution.\n"
    "- Inside 'body', use only plain text or Telegram-safe <b> and <i> tags. No raw URLs."
)


class CryptoPost(BaseModel):
    """Structured JSON output returned by Gemini in a single API call."""

    headline: str = Field(
        description="Punchy 5-9 word magazine-style headline for the visual card. No emojis."
    )
    big_stat: str = Field(
        description="Short 2-4 word visual badge for the card, e.g. '$86M HACK', 'FEAR AT 16', 'BTC +3.4%'."
    )
    hook: str = Field(
        description="One scroll-stopping opening line (under 120 chars) using a real number, contrast, or tension."
    )
    body: str = Field(
        description="Crisp, conversational take (2-4 short lines or tight '• ' bullets, under 420 chars). Only <b>/<i> allowed."
    )
    engagement_prompt: str = Field(
        description="One short, natural question or debate prompt (under 90 chars) to spark reactions and forwards."
    )
    primary_topic: str = Field(
        description="Main asset or theme, e.g. Bitcoin, Solana, Security, Regulation."
    )
    source_index: int = Field(
        default=1,
        description="1-based index of the single news candidate you focused on most (1 if no news list).",
    )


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
        mode_desc,
        "",
        "Live Market Snapshot:",
        market.format_compact_summary(),
    ]

    if news_items:
        lines.append("")
        lines.append("Unseen News Candidates (stick strictly to facts here):")
        for idx, item in enumerate(news_items, start=1):
            lines.append(f"{idx}. [{item.source}] {item.title}")
            if item.summary:
                lines.append(f"   Context: {item.summary}")

    if recent_topics:
        lines.append("")
        lines.append(
            f"Recently covered (pick something fresher if possible): {', '.join(recent_topics)}"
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
                    "temperature": 0.75,
                    "max_output_tokens": 650,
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
