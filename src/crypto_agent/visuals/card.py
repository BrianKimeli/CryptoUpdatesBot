"""Generates crisp 1200x630 dark-mode market intelligence cards using Pillow."""

from __future__ import annotations

import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from crypto_agent.sources.market import MarketSnapshot

# Dark-mode palette
BG_COLOR = (11, 17, 32)         # #0B1120
PANEL_COLOR = (19, 28, 49)      # #131C31
BORDER_COLOR = (30, 41, 59)     # #1E293B
ACCENT_BLUE = (56, 189, 248)    # #38BDF8
TEXT_PRIMARY = (248, 250, 252)  # #F8FAFC
TEXT_MUTED = (148, 163, 184)    # #94A3B8
GREEN = (16, 185, 129)          # #10B981
RED = (239, 68, 68)             # #EF4444
AMBER = (245, 158, 11)          # #F59E0B

MODE_LABELS: dict[str, str] = {
    "pulse": "MARKET PULSE",
    "morning": "MORNING BRIEF",
    "news": "NEWS RADAR",
    "evening": "EVENING RECAP",
}


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "DejaVuSans-Bold.ttf",
            "arialbd.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "DejaVuSans.ttf",
            "arial.ttf",
        ]
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _format_price(price: float) -> str:
    if price >= 1000:
        return f"${price:,.0f}"
    if price >= 1:
        return f"${price:,.2f}"
    return f"${price:,.4f}"


def render_market_card(
    market: MarketSnapshot,
    mode: str,
    headline: str,
    subtitle: str,
    channel_handle: str,
    output_path: Path,
) -> Path:
    """Render a 1200x630 dark-mode PNG market card and return its path."""
    width, height = 1200, 630
    img = Image.new("RGB", (width, height), BG_COLOR)
    draw = ImageDraw.Draw(img)

    # Outer accent stripe
    draw.rectangle([0, 0, width, 6], fill=ACCENT_BLUE)

    # Fonts
    font_brand = _load_font(22, bold=True)
    font_badge = _load_font(16, bold=True)
    font_time = _load_font(16, bold=False)
    font_headline = _load_font(44, bold=True)
    font_subtitle = _load_font(22, bold=False)
    font_symbol = _load_font(20, bold=True)
    font_price = _load_font(30, bold=True)
    font_pct = _load_font(18, bold=True)
    font_footer = _load_font(17, bold=False)

    # Top bar
    pad_x = 56
    draw.text((pad_x, 34), channel_handle, fill=ACCENT_BLUE, font=font_brand)

    badge_text = MODE_LABELS.get(mode.lower(), mode.upper())
    badge_x = 300
    b_box = draw.textbbox((0, 0), badge_text, font=font_badge)
    badge_w = (b_box[2] - b_box[0]) + 32
    draw.rounded_rectangle(
        [badge_x, 30, badge_x + badge_w, 64],
        radius=17,
        fill=PANEL_COLOR,
        outline=ACCENT_BLUE,
        width=1,
    )
    draw.text((badge_x + 16, 38), badge_text, fill=TEXT_PRIMARY, font=font_badge)

    # Timestamp right-aligned
    time_text = market.fetched_at
    bbox = draw.textbbox((0, 0), time_text, font=font_time)
    time_w = bbox[2] - bbox[0]
    draw.text((width - pad_x - time_w, 39), time_text, fill=TEXT_MUTED, font=font_time)

    # Subtle divider
    draw.line([(pad_x, 82), (width - pad_x, 82)], fill=BORDER_COLOR, width=1)

    # Headline (wrapped to max 2 lines)
    wrapped = textwrap.wrap((headline or "Crypto Market Update").strip(), width=38)[:2]
    y_cursor = 108
    for line in wrapped:
        draw.text((pad_x, y_cursor), line, fill=TEXT_PRIMARY, font=font_headline)
        y_cursor += 54

    # Subtitle
    sub_text = (subtitle or "Live prices, momentum, and market overview").strip()
    draw.text((pad_x, y_cursor + 8), sub_text, fill=TEXT_MUTED, font=font_subtitle)

    # Coin quote tiles (up to 4)
    coins = market.coins[:4]
    tiles_top = 290
    tiles_height = 165
    gap = 22
    total_w = width - 2 * pad_x
    tile_w = (total_w - gap * 3) // 4

    for idx in range(4):
        tx = pad_x + idx * (tile_w + gap)
        draw.rounded_rectangle(
            [tx, tiles_top, tx + tile_w, tiles_top + tiles_height],
            radius=16,
            fill=PANEL_COLOR,
            outline=BORDER_COLOR,
            width=1,
        )
        if idx < len(coins):
            coin = coins[idx]
            pct_color = GREEN if coin.change_24h_pct >= 0 else RED
            sign = "+" if coin.change_24h_pct >= 0 else ""

            draw.text((tx + 22, tiles_top + 22), coin.symbol.upper(), fill=TEXT_MUTED, font=font_symbol)
            draw.text((tx + 22, tiles_top + 58), _format_price(coin.price_usd), fill=TEXT_PRIMARY, font=font_price)

            pct_text = f"{sign}{coin.change_24h_pct:.2f}% 24h"
            draw.rounded_rectangle(
                [tx + 22, tiles_top + 112, tx + tile_w - 22, tiles_top + 144],
                radius=10,
                fill=(20, 42, 42) if coin.change_24h_pct >= 0 else (48, 22, 28),
            )
            draw.text((tx + 34, tiles_top + 118), pct_text, fill=pct_color, font=font_pct)
        else:
            draw.text((tx + 22, tiles_top + 68), "Data N/A", fill=TEXT_MUTED, font=font_symbol)

    # Fear & Greed bar
    bar_panel_top = 486
    draw.rounded_rectangle(
        [pad_x, bar_panel_top, width - pad_x, 566],
        radius=14,
        fill=PANEL_COLOR,
        outline=BORDER_COLOR,
        width=1,
    )
    fg = market.fear_greed
    if fg is not None:
        fg_val = max(0, min(100, fg.value))
        fg_color = GREEN if fg_val >= 60 else (RED if fg_val <= 40 else AMBER)
        draw.text(
            (pad_x + 24, bar_panel_top + 16),
            f"FEAR & GREED INDEX:  {fg_val}/100  —  {fg.classification.upper()}",
            fill=TEXT_PRIMARY,
            font=font_badge,
        )
        bar_left = pad_x + 24
        bar_right = width - pad_x - 24
        bar_top = bar_panel_top + 48
        bar_bottom = bar_panel_top + 62
        draw.rounded_rectangle([bar_left, bar_top, bar_right, bar_bottom], radius=7, fill=(30, 41, 59))
        fill_x = bar_left + int((bar_right - bar_left) * (fg_val / 100.0))
        if fill_x > bar_left + 10:
            draw.rounded_rectangle([bar_left, bar_top, fill_x, bar_bottom], radius=7, fill=fg_color)
    else:
        draw.text(
            (pad_x + 24, bar_panel_top + 30),
            "FEAR & GREED INDEX:  TEMPORARILY UNAVAILABLE",
            fill=TEXT_MUTED,
            font=font_badge,
        )

    # Footer
    draw.text(
        (pad_x, 586),
        "Market Intelligence • Not financial advice",
        fill=TEXT_MUTED,
        font=font_footer,
    )
    brand_right = f"Powered by {channel_handle}"
    rb_box = draw.textbbox((0, 0), brand_right, font=font_footer)
    draw.text((width - pad_x - (rb_box[2] - rb_box[0]), 586), brand_right, fill=TEXT_MUTED, font=font_footer)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="PNG")
    return output_path
