"""Tests for the Gemini Interactions API writer using a mocked SDK client."""

import json
from pathlib import Path
from types import SimpleNamespace

from crypto_agent.ai.writer import CryptoPost, generate_post
from crypto_agent.config import Settings
from crypto_agent.sources.market import CoinQuote, FearGreed, MarketSnapshot
from crypto_agent.sources.news import NewsItem
from crypto_agent.storage import StateStore


class _FakeInteractions:
    def __init__(self, payload: dict, input_tokens: int = 250, output_tokens: int = 180) -> None:
        self._payload = payload
        self._usage = SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            output_text=json.dumps(self._payload),
            usage=self._usage,
        )


class _FakeClient:
    def __init__(self, payload: dict) -> None:
        self.interactions = _FakeInteractions(payload)


def test_generate_post_parses_structured_output_and_records_usage(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    settings = Settings(gemini_api_key="test-key", max_daily_gemini_calls=2)
    payload = {
        "headline": "Bitcoin Holds Key Support Ahead of Macro Data",
        "summary": "<b>BTC</b> consolidated near $98K while spot volume stayed steady.",
        "key_takeaways": [
            "Bitcoin remains firm above short-term support.",
            "Traders are watching upcoming inflation prints.",
        ],
        "primary_topic": "Bitcoin",
        "card_subtitle": "BTC steadies as traders await data",
    }
    fake_client = _FakeClient(payload)
    market = MarketSnapshot(
        coins=[CoinQuote("BTC", "Bitcoin", 98000.0, 1.8, 30_000_000_000.0)],
        fear_greed=FearGreed(65, "Greed", 2),
    )
    news = [
        NewsItem(
            title="Bitcoin holds near 98K",
            url="https://example.com/btc",
            source="CoinDesk",
            published="2026-12-27",
            summary="Steady ETF flows supported price action.",
        )
    ]

    result = generate_post("morning", market, news, ["Solana"], settings, store, client=fake_client)
    assert isinstance(result, CryptoPost)
    assert result.primary_topic == "Bitcoin"
    assert store.get_today_usage() == (1, 250, 180)
    assert len(fake_client.interactions.calls) == 1
    call = fake_client.interactions.calls[0]
    assert call["model"] == "gemini-3.5-flash-lite"
    assert call["store"] is False
    assert call["response_format"]["mime_type"] == "application/json"


def test_generate_post_respects_daily_budget_cap(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.db")
    store.record_gemini_usage(100, 50)
    settings = Settings(gemini_api_key="test-key", max_daily_gemini_calls=1)
    fake_client = _FakeClient({})

    result = generate_post(
        "news",
        MarketSnapshot(),
        [],
        [],
        settings,
        store,
        client=fake_client,
    )
    assert result is None
    assert len(fake_client.interactions.calls) == 0
