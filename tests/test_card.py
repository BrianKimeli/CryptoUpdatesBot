"""Tests for all 3 dark-mode visual card templates."""

import io
from pathlib import Path

from PIL import Image

from crypto_agent.sources.market import CoinQuote, FearGreed, MarketSnapshot
from crypto_agent.visuals.card import render_market_card


def _sample_market() -> MarketSnapshot:
    return MarketSnapshot(
        coins=[
            CoinQuote("BTC", "Bitcoin", 50200.0, 2.45, 42_000_000_000.0, [48500, 48900, 49200, 49000, 49800, 50200]),
            CoinQuote("ETH", "Ethereum", 1620.5, -1.35, 18_000_000_000.0, [1680, 1660, 1675, 1640, 1630, 1620]),
            CoinQuote("SOL", "Solana", 62.75, 6.80, 7_500_000_000.0, [56, 58, 57, 60, 61, 62.75]),
            CoinQuote("BNB", "BNB", 472.10, 0.45, 2_100_000_000.0, [468, 469, 470, 471, 470, 472]),
            CoinQuote("XRP", "XRP", 0.8120, -3.20, 1_900_000_000.0, [0.85, 0.84, 0.83, 0.82, 0.815, 0.812]),
        ],
        fear_greed=FearGreed(value=24, classification="Extreme Fear", delta=-2),
        fetched_at="2026-12-28 11:40 UTC",
    )


def test_render_sparkline_card(tmp_path: Path) -> None:
    out = render_market_card(
        market=_sample_market(),
        mode="morning",
        headline="Bitcoin Bounces While Traders Stay Nervous",
        big_stat="FEAR AT 24",
        channel_handle="@TheFinesseQ",
        output_path=tmp_path / "morning.png",
    )
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (1200, 630)
        assert img.mode == "RGB"


def test_render_news_hero_card_with_photo_and_fallback(tmp_path: Path) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (800, 450), (40, 90, 140)).save(buf, format="JPEG")
    photo_bytes = buf.getvalue()

    out_photo = render_market_card(
        market=_sample_market(),
        mode="news",
        headline="Exchange Loses Millions in Holiday Security Breach",
        big_stat="$86M HACK",
        source_name="Cointelegraph",
        channel_handle="@TheFinesseQ",
        output_path=tmp_path / "news_photo.png",
        article_image_bytes=photo_bytes,
    )
    out_fallback = render_market_card(
        market=_sample_market(),
        mode="news",
        headline="Exchange Loses Millions in Holiday Security Breach",
        big_stat="$86M HACK",
        source_name="Cointelegraph",
        channel_handle="@TheFinesseQ",
        output_path=tmp_path / "news_fallback.png",
        article_image_bytes=None,
    )
    for path in (out_photo, out_fallback):
        assert path.exists()
        with Image.open(path) as img:
            assert img.size == (1200, 630)


def test_render_evening_movers_card(tmp_path: Path) -> None:
    out = render_market_card(
        market=_sample_market(),
        mode="evening",
        headline="Solana Runs Away While XRP Slides",
        big_stat="SOL +6.8%",
        channel_handle="@TheFinesseQ",
        output_path=tmp_path / "evening.png",
    )
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (1200, 630)


def test_render_market_card_empty_fallback(tmp_path: Path) -> None:
    out = render_market_card(
        market=MarketSnapshot(coins=[], fear_greed=None, fetched_at="2026-12-28 11:40 UTC"),
        mode="pulse",
        headline="Live Crypto Market Check",
        big_stat="LIVE",
        channel_handle="@TheFinesseQ",
        output_path=tmp_path / "empty_card.png",
    )
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (1200, 630)
