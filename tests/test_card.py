"""Tests for the dark-mode PNG market card renderer."""

from pathlib import Path

from PIL import Image

from crypto_agent.sources.market import CoinQuote, FearGreed, MarketSnapshot
from crypto_agent.visuals.card import render_market_card


def test_render_market_card_with_data(tmp_path: Path) -> None:
    market = MarketSnapshot(
        coins=[
            CoinQuote("BTC", "Bitcoin", 98500.0, 3.42, 42_000_000_000.0),
            CoinQuote("ETH", "Ethereum", 3420.5, -1.25, 18_000_000_000.0),
            CoinQuote("SOL", "Solana", 215.75, 6.80, 7_500_000_000.0),
            CoinQuote("BNB", "BNB", 690.10, 0.45, 2_100_000_000.0),
        ],
        fear_greed=FearGreed(value=72, classification="Greed", delta=5),
        fetched_at="2026-12-27 16:00 UTC",
    )
    out = render_market_card(
        market=market,
        mode="morning",
        headline="Bitcoin Leads Broad Crypto Momentum Higher",
        subtitle="Strong ETF inflows lift major layer-1 assets",
        channel_handle="@uptodatecrypto",
        output_path=tmp_path / "card.png",
    )
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (1200, 630)
        assert img.mode == "RGB"


def test_render_market_card_empty_fallback(tmp_path: Path) -> None:
    out = render_market_card(
        market=MarketSnapshot(coins=[], fear_greed=None, fetched_at="2026-12-27 16:00 UTC"),
        mode="pulse",
        headline="Live Crypto Market Snapshot",
        subtitle="Data temporarily unavailable",
        channel_handle="@uptodatecrypto",
        output_path=tmp_path / "empty_card.png",
    )
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (1200, 630)
