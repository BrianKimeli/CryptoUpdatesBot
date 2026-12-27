"""Application configuration and defaults loaded from environment / .env."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Free, no-key-required crypto RSS feeds
RSS_FEEDS: list[tuple[str, str]] = [
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("Cointelegraph", "https://cointelegraph.com/rss"),
    ("Decrypt", "https://decrypt.co/feed"),
    ("The Block", "https://www.theblock.co/rss.xml"),
]

# CoinGecko coin IDs tracked for live cards and market briefs
TRACKED_COINS: list[str] = [
    "bitcoin",
    "ethereum",
    "solana",
    "binancecoin",
    "ripple",
]


class Settings(BaseSettings):
    """Runtime settings validated from environment variables and optional .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    telegram_bot_token: str = ""
    telegram_channel_id: str = "@uptodatecrypto"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    max_daily_gemini_calls: int = 4

    cta_label: str = ""
    cta_url: str = ""
    cta2_label: str = ""
    cta2_url: str = ""

    dry_run: bool = False
    state_db_path: Path = Path("data/state.db")
    output_dir: Path = Path("output")
