# Crypto Market Intelligence Telegram Agent (`@uptodatecrypto`)

A **$0/month**, low-token Telegram channel agent built with the modern **`google-genai` Interactions API**, free live market/RSS feeds, branded dark-mode PNG chart cards, SQLite pre-AI deduplication, and GitHub Actions scheduling.

## Security First
Before running live:
1. Revoke the old bot tokens in `@BotFather` (`/revoke`) and generate a fresh token.
2. Delete the old Gemini API key in Google AI Studio and create a **new key in a separate Google Cloud project** so this bot never shares rate limits with your other agents.
3. Never commit `.env` or paste secrets into chat.

## Schedule & Token Budget
| Time (EAT) | Mode | Gemini Calls | What It Posts |
|---|---|---|---|
| 08:30 | `morning` | 1 | Overnight market brief + top news |
| 12:30 | `pulse` | **0** | Live prices + Fear & Greed card |
| 16:00 | `news` | 1 | Deep dive on top unseen RSS story |
| 20:00 | `evening` | 1 | Daily recap & momentum |

Total: **3 Gemini calls/day** (hard-capped at `MAX_DAILY_GEMINI_CALLS=4` in SQLite). If the cap is hit or no API key is configured, the agent gracefully falls back to a **0-token `pulse`** post.

## Local Setup
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e . --no-deps
Copy-Item .env.example .env
```

Fill in `.env`, then preview locally without posting:
```powershell
python -m crypto_agent.runner --mode pulse --dry-run
python -m crypto_agent.runner --mode morning --dry-run
python -m crypto_agent.runner --status
```

Generated preview artifacts are saved to:
- `output/market_card.png` (`1200×630` dark-mode card)
- `output/last_post.html` (formatted Telegram HTML caption)

## Testing
```powershell
pytest -v
```

## $0 Hosting on GitHub Actions
Push this repository (private is recommended) and add these **Repository Secrets**:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHANNEL_ID` (e.g. `@uptodatecrypto`)
- `GEMINI_API_KEY`
- Optional monetization CTAs: `CTA_LABEL`, `CTA_URL`, `CTA2_LABEL`, `CTA2_URL`

Legacy scripts and `.pkl` files were moved into the gitignored `archive/` folder.
