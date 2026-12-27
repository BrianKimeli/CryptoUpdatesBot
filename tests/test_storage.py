"""Tests for SQLite deduplication, topic history, and daily Gemini budget enforcement."""

from pathlib import Path

from crypto_agent.storage import StateStore


def test_url_and_fuzzy_title_dedupe(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    url = "https://www.coindesk.com/markets/2026/bitcoin-breaks-record/?utm_source=rss"
    title = "Bitcoin breaks new all-time high amid strong ETF inflows"

    assert not store.is_article_seen(url, title)
    store.mark_article_seen(url, title, "CoinDesk")

    # Exact normalized URL match (query params ignored)
    assert store.is_article_seen("https://www.coindesk.com/markets/2026/bitcoin-breaks-record/", "Different title")

    # Fuzzy title match on a different URL
    assert store.is_article_seen(
        "https://cointelegraph.com/news/btc-ath-etf",
        "Bitcoin breaks new all-time high amid ETF inflows today",
    )

    # Completely different story should pass
    assert not store.is_article_seen(
        "https://decrypt.co/news/solana-upgrade",
        "Solana validators approve major throughput upgrade",
    )


def test_daily_gemini_budget_cap(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    assert store.can_call_gemini(max_daily=2)

    store.record_gemini_usage(input_tokens=300, output_tokens=150)
    assert store.can_call_gemini(max_daily=2)
    assert store.get_today_usage() == (1, 300, 150)

    store.record_gemini_usage(input_tokens=400, output_tokens=200)
    assert not store.can_call_gemini(max_daily=2)
    assert store.get_today_usage() == (2, 700, 350)

    summary = store.get_status_summary(max_daily=2)
    assert summary["gemini_calls_used"] == 2
    assert summary["gemini_calls_remaining"] == 0


def test_recent_topics_ordering(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    store.record_post("morning", "Bitcoin", "BTC Morning Brief", "101")
    store.record_post("news", "DeFi", "DeFi TVL Update", "102")
    store.record_post("evening", "Ethereum", "ETH Evening Recap", "103")

    assert store.recent_topics(limit=2) == ["Ethereum", "DeFi"]
