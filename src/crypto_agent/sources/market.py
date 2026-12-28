"""Free, no-key-required crypto market data fetcher (CoinGecko + Alternative.me)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx

logger = logging.getLogger(__name__)

COINGECKO_MARKETS_URL = "https://api.coingecko.com/api/v3/coins/markets"
FEAR_GREED_URL = "https://api.alternative.me/fng/"


@dataclass(slots=True)
class CoinQuote:
    symbol: str
    name: str
    price_usd: float
    change_24h_pct: float
    volume_24h_usd: float
    sparkline_7d: list[float] = field(default_factory=list)


@dataclass(slots=True)
class FearGreed:
    value: int
    classification: str
    delta: int = 0


@dataclass(slots=True)
class MarketSnapshot:
    coins: list[CoinQuote] = field(default_factory=list)
    fear_greed: FearGreed | None = None
    fetched_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    )

    def top_mover(self) -> CoinQuote | None:
        if not self.coins:
            return None
        return max(self.coins, key=lambda c: abs(c.change_24h_pct))

    def format_compact_summary(self) -> str:
        lines: list[str] = []
        for coin in self.coins:
            sign = "+" if coin.change_24h_pct >= 0 else ""
            lines.append(
                f"{coin.symbol.upper()}: ${coin.price_usd:,.2f} ({sign}{coin.change_24h_pct:.2f}% 24h)"
            )
        if self.fear_greed is not None:
            delta_str = ""
            if self.fear_greed.delta != 0:
                dsign = "+" if self.fear_greed.delta > 0 else ""
                delta_str = f" ({dsign}{self.fear_greed.delta} vs yesterday)"
            lines.append(
                f"Fear & Greed: {self.fear_greed.value}/100 - {self.fear_greed.classification}{delta_str}"
            )
        return "\n".join(lines) if lines else "Market data temporarily unavailable."


async def _get_json_with_retry(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, str | int],
    retries: int = 2,
) -> object | None:
    for attempt in range(retries + 1):
        try:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            if attempt >= retries:
                logger.warning("Failed fetching %s after %d attempts: %s", url, retries + 1, exc)
                return None
            await asyncio.sleep(1.5 * (attempt + 1))
    return None


async def fetch_market_snapshot(coin_ids: list[str]) -> MarketSnapshot:
    """Fetch live coin quotes and Fear & Greed index with graceful partial fallback."""
    snapshot = MarketSnapshot()
    headers = {"User-Agent": "crypto-agent/1.0 (+https://github.com)"}

    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        cg_task = _get_json_with_retry(
            client,
            COINGECKO_MARKETS_URL,
            params={
                "vs_currency": "usd",
                "ids": ",".join(coin_ids),
                "order": "market_cap_desc",
                "sparkline": "true",
                "price_change_percentage": "24h",
            },
        )
        fg_task = _get_json_with_retry(
            client,
            FEAR_GREED_URL,
            params={"limit": 2},
        )
        cg_data, fg_data = await asyncio.gather(cg_task, fg_task)

    if isinstance(cg_data, list):
        for item in cg_data:
            if not isinstance(item, dict):
                continue
            try:
                raw_spark = (item.get("sparkline_in_7d") or {}).get("price") or []
                sparkline: list[float] = []
                if isinstance(raw_spark, list):
                    for pt in raw_spark:
                        try:
                            sparkline.append(float(pt))
                        except (TypeError, ValueError):
                            continue
                snapshot.coins.append(
                    CoinQuote(
                        symbol=str(item.get("symbol", "")).upper(),
                        name=str(item.get("name", "")),
                        price_usd=float(item.get("current_price") or 0.0),
                        change_24h_pct=float(item.get("price_change_percentage_24h") or 0.0),
                        volume_24h_usd=float(item.get("total_volume") or 0.0),
                        sparkline_7d=sparkline,
                    )
                )
            except (TypeError, ValueError):
                continue

    if isinstance(fg_data, dict):
        entries = fg_data.get("data", [])
        if isinstance(entries, list) and entries:
            try:
                today_val = int(entries[0]["value"])
                today_cls = str(entries[0].get("value_classification", "Neutral"))
                delta = 0
                if len(entries) >= 2:
                    yesterday_val = int(entries[1]["value"])
                    delta = today_val - yesterday_val
                snapshot.fear_greed = FearGreed(
                    value=today_val,
                    classification=today_cls,
                    delta=delta,
                )
            except (KeyError, TypeError, ValueError):
                pass

    return snapshot
