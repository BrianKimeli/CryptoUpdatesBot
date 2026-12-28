"""Three distinct 1200x630 editorial dark-mode visual card templates (0 tokens).

- ``morning`` / ``pulse``: 7-Day Sparkline Dashboard with translucent area fills.
- ``news``: Editorial Hero Card using the real article cover photo + dark gradient scrim
  (falls back to a bold typographic stat card when no photo is available).
- ``evening``: Daily Movers Diverging Bar Chart + Biggest Mover spotlight.
"""

from __future__ import annotations

import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from crypto_agent.sources.market import CoinQuote, MarketSnapshot

WIDTH, HEIGHT = 1200, 630

# Palette (RGBA-friendly)
BG = (7, 12, 24, 255)             # #070C18
PANEL = (17, 25, 44, 255)         # #11192C
PANEL_SOFT = (17, 25, 44, 210)
BORDER = (36, 49, 76, 255)        # #24314C
ACCENT = (56, 189, 248, 255)      # #38BDF8
ACCENT_FILL = (56, 189, 248, 36)
TEXT = (248, 250, 252, 255)       # #F8FAFC
MUTED = (148, 163, 184, 255)      # #94A3B8
GREEN = (16, 185, 129, 255)       # #10B981
GREEN_SOFT = (16, 185, 129, 48)
GREEN_PILL_BG = (17, 47, 46, 255) # solid dark-emerald for crisp text contrast
RED = (244, 63, 94, 255)          # #F43F5E
RED_SOFT = (244, 63, 94, 48)
RED_PILL_BG = (54, 21, 34, 255)   # solid dark-crimson for crisp text contrast
AMBER = (245, 158, 11, 255)       # #F59E0B

MODE_LABELS: dict[str, str] = {
    "pulse": "MARKET PULSE",
    "morning": "MORNING BRIEF",
    "news": "NEWS RADAR",
    "evening": "EVENING WRAP",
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


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    text_color: tuple[int, int, int, int],
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int] | None = None,
    pad_x: int = 16,
    height: int = 34,
) -> int:
    """Draw a tightly fitted rounded pill and return its rendered width."""
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    w = tw + pad_x * 2
    draw.rounded_rectangle(
        [x, y, x + w, y + height],
        radius=height // 2,
        fill=fill,
        outline=outline,
        width=2 if outline else 0,
    )
    ty = y + (height - th) // 2 - bbox[1]
    draw.text((x + pad_x, ty), text, fill=text_color, font=font)
    return w


def _draw_sparkline(
    base: Image.Image,
    points: list[float],
    box: tuple[int, int, int, int],
    positive: bool,
) -> None:
    """Draw a 7-day sparkline curve with translucent area fill onto an RGBA image."""
    x0, y0, x1, y1 = box
    w = max(1, x1 - x0)
    h = max(1, y1 - y0)
    line_color = GREEN if positive else RED
    fill_color = GREEN_SOFT if positive else RED_SOFT

    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    if len(points) >= 2:
        # Downsample very dense series for clean strokes
        step = max(1, len(points) // 48)
        sampled = points[::step]
        if sampled[-1] != points[-1]:
            sampled.append(points[-1])

        pmin = min(sampled)
        pmax = max(sampled)
        span = pmax - pmin or 1.0
        coords: list[tuple[float, float]] = []
        for idx, val in enumerate(sampled):
            px = x0 + (idx / (len(sampled) - 1)) * w
            py = y1 - ((val - pmin) / span) * (h - 6) - 3
            coords.append((px, py))

        poly = [(x0, y1)] + coords + [(x1, y1)]
        odraw.polygon(poly, fill=fill_color)
        odraw.line(coords, fill=line_color, width=3, joint="curve")
    else:
        mid_y = y0 + h // 2
        odraw.line([(x0, mid_y), (x1, mid_y)], fill=line_color, width=2)

    base.alpha_composite(overlay)


def _draw_top_bar(
    draw: ImageDraw.ImageDraw,
    channel_handle: str,
    mode: str,
    right_text: str,
    pad_x: int = 56,
) -> None:
    font_brand = _load_font(22, bold=True)
    font_badge = _load_font(15, bold=True)
    font_time = _load_font(16, bold=False)

    draw.rectangle([0, 0, WIDTH, 6], fill=ACCENT)
    draw.text((pad_x, 34), channel_handle, fill=ACCENT, font=font_brand)

    b_bbox = draw.textbbox((0, 0), channel_handle, font=font_brand)
    badge_x = pad_x + (b_bbox[2] - b_bbox[0]) + 22
    mode_label = MODE_LABELS.get(mode.lower(), mode.upper())
    _draw_pill(draw, badge_x, 31, mode_label, font_badge, TEXT, PANEL_SOFT, outline=ACCENT, height=34)

    r_box = draw.textbbox((0, 0), right_text, font=font_time)
    draw.text((WIDTH - pad_x - (r_box[2] - r_box[0]), 39), right_text, fill=MUTED, font=font_time)


def _draw_footer(draw: ImageDraw.ImageDraw, channel_handle: str, left_label: str = "Not financial advice") -> None:
    pad_x = 56
    font_footer = _load_font(16, bold=False)
    draw.text((pad_x, 588), left_label, fill=MUTED, font=font_footer)
    r_text = channel_handle
    rb = draw.textbbox((0, 0), r_text, font=font_footer)
    draw.text((WIDTH - pad_x - (rb[2] - rb[0]), 588), r_text, fill=MUTED, font=font_footer)


def _render_sparkline_card(
    market: MarketSnapshot,
    mode: str,
    headline: str,
    big_stat: str,
    channel_handle: str,
) -> Image.Image:
    """Morning / Pulse template: 4 coin tiles with real 7-day sparklines."""
    img = Image.new("RGBA", (WIDTH, HEIGHT), BG)

    # Subtle ambient top-right glow
    glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse([780, -180, 1320, 320], fill=(56, 189, 248, 22))
    img.alpha_composite(glow)

    draw = ImageDraw.Draw(img)
    pad_x = 56
    _draw_top_bar(draw, channel_handle, mode, market.fetched_at, pad_x)
    draw.line([(pad_x, 82), (WIDTH - pad_x, 82)], fill=BORDER, width=1)

    font_headline = _load_font(44, bold=True)
    font_badge = _load_font(15, bold=True)
    font_symbol = _load_font(19, bold=True)
    font_price = _load_font(31, bold=True)
    font_pct = _load_font(17, bold=True)
    font_small = _load_font(13, bold=True)

    # Optional stat badge on right of headline row
    stat_w = 0
    if big_stat.strip():
        s_txt = big_stat.strip().upper()[:22]
        sb = draw.textbbox((0, 0), s_txt, font=font_badge)
        stat_w = (sb[2] - sb[0]) + 36
        _draw_pill(draw, WIDTH - pad_x - stat_w, 108, s_txt, font_badge, BG, ACCENT, height=36)

    wrap_width = 31 if stat_w else 39
    wrapped = textwrap.wrap((headline or "Crypto Market Check").strip(), width=wrap_width)[:2]
    y_cursor = 104
    for line in wrapped:
        draw.text((pad_x, y_cursor), line, fill=TEXT, font=font_headline)
        y_cursor += 54

    # 4 Sparkline Tiles
    tiles_top = 248
    tiles_h = 228
    gap = 20
    tile_w = (WIDTH - 2 * pad_x - gap * 3) // 4
    coins = market.coins[:4]

    for idx in range(4):
        tx = pad_x + idx * (tile_w + gap)
        draw.rounded_rectangle(
            [tx, tiles_top, tx + tile_w, tiles_top + tiles_h],
            radius=18,
            fill=PANEL,
            outline=BORDER,
            width=1,
        )
        if idx < len(coins):
            coin = coins[idx]
            positive = coin.change_24h_pct >= 0
            pct_color = GREEN if positive else RED
            pct_bg = GREEN_PILL_BG if positive else RED_PILL_BG
            sign = "+" if positive else ""

            draw.text((tx + 20, tiles_top + 18), coin.symbol.upper(), fill=MUTED, font=font_symbol)
            draw.text((tx + tile_w - 48, tiles_top + 22), "7D", fill=(100, 116, 139, 255), font=font_small)
            draw.text((tx + 20, tiles_top + 50), _format_price(coin.price_usd), fill=TEXT, font=font_price)

            _draw_pill(
                draw,
                tx + 20,
                tiles_top + 96,
                f"{sign}{coin.change_24h_pct:.2f}%",
                font_pct,
                pct_color,
                pct_bg,
                pad_x=12,
                height=30,
            )

            # Sparkline region
            _draw_sparkline(
                img,
                coin.sparkline_7d,
                (tx + 16, tiles_top + 144, tx + tile_w - 16, tiles_top + tiles_h - 18),
                positive=positive,
            )
            # Re-bind draw after alpha_composite
            draw = ImageDraw.Draw(img)
        else:
            draw.text((tx + 20, tiles_top + 96), "Data N/A", fill=MUTED, font=font_symbol)

    # Compact Fear & Greed strip
    fg_top = 502
    draw.rounded_rectangle([pad_x, fg_top, WIDTH - pad_x, 568], radius=14, fill=PANEL, outline=BORDER, width=1)
    fg = market.fear_greed
    if fg is not None:
        fg_val = max(0, min(100, fg.value))
        fg_color = GREEN if fg_val >= 60 else (RED if fg_val <= 40 else AMBER)
        draw.text(
            (pad_x + 22, fg_top + 12),
            f"FEAR & GREED  •  {fg_val}/100  {fg.classification.upper()}",
            fill=TEXT,
            font=font_badge,
        )
        bar_l, bar_r = pad_x + 22, WIDTH - pad_x - 22
        draw.rounded_rectangle([bar_l, fg_top + 42, bar_r, fg_top + 54], radius=6, fill=(30, 41, 59, 255))
        fill_x = bar_l + int((bar_r - bar_l) * (fg_val / 100.0))
        if fill_x > bar_l + 8:
            draw.rounded_rectangle([bar_l, fg_top + 42, fill_x, fg_top + 54], radius=6, fill=fg_color)
    else:
        draw.text((pad_x + 22, fg_top + 24), "FEAR & GREED  •  UNAVAILABLE", fill=MUTED, font=font_badge)

    _draw_footer(draw, channel_handle, "7-day trend • Not financial advice")
    return img


def _render_news_hero_card(
    market: MarketSnapshot,
    headline: str,
    big_stat: str,
    source_name: str,
    channel_handle: str,
    article_image_bytes: bytes | None,
) -> Image.Image:
    """News template: real cover photo with dark gradient scrim, or bold editorial stat card."""
    pad_x = 56
    has_photo = False
    img = Image.new("RGBA", (WIDTH, HEIGHT), BG)

    if article_image_bytes:
        try:
            with Image.open(io.BytesIO(article_image_bytes)) as src:
                cover = ImageOps.fit(src.convert("RGBA"), (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS)
                img.paste(cover, (0, 0))
                has_photo = True
        except Exception:
            has_photo = False

    if has_photo:
        # Smooth vertical gradient scrim (light tint top, near-opaque dark bottom for crisp text)
        scrim = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(scrim)
        for y in range(HEIGHT):
            ratio = y / (HEIGHT - 1)
            if ratio < 0.25:
                alpha = int(155 - ratio * 200)  # subtle top band for channel/pill
            else:
                alpha = int(105 + ((ratio - 0.25) / 0.75) ** 1.25 * 145)
            alpha = max(0, min(250, alpha))
            sdraw.line([(0, y), (WIDTH, y)], fill=(7, 12, 24, alpha))
        img.alpha_composite(scrim)
    else:
        # Bold typographic fallback with geometric accents
        accent_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        adraw = ImageDraw.Draw(accent_layer)
        adraw.ellipse([760, -140, 1360, 440], fill=(244, 63, 94, 34))
        adraw.ellipse([-120, 320, 380, 760], fill=(56, 189, 248, 28))
        for gx in range(820, 1200, 36):
            adraw.line([(gx, 80), (gx, 420)], fill=(255, 255, 255, 10), width=1)
        for gy in range(80, 440, 36):
            adraw.line([(820, gy), (1200, gy)], fill=(255, 255, 255, 10), width=1)
        img.alpha_composite(accent_layer)

    draw = ImageDraw.Draw(img)
    right_label = source_name.upper() if source_name else market.fetched_at
    _draw_top_bar(draw, channel_handle, "news", right_label, pad_x)

    font_stat = _load_font(20, bold=True)
    font_headline = _load_font(54, bold=True)
    font_hero_stat = _load_font(78, bold=True)

    # Display oversized stat on typographic fallback
    stat_text = (big_stat or "BREAKING").strip().upper()[:22]
    if not has_photo and big_stat.strip():
        draw.text((pad_x, 148), stat_text, fill=ACCENT, font=font_hero_stat)
        headline_top = 258
    else:
        # Compact high-contrast stat pill right above headline
        _draw_pill(draw, pad_x, 302, stat_text, font_stat, BG, ACCENT, pad_x=18, height=40)
        headline_top = 362

    wrapped = textwrap.wrap((headline or "Top Crypto Story Today").strip(), width=30)[:3]
    y_cursor = headline_top
    for line in wrapped:
        # Subtle shadow for extra legibility over photos
        draw.text((pad_x + 2, y_cursor + 2), line, fill=(0, 0, 0, 180), font=font_headline)
        draw.text((pad_x, y_cursor), line, fill=TEXT, font=font_headline)
        y_cursor += 62

    # Thin accent rule above footer
    draw.line([(pad_x, 572), (WIDTH - pad_x, 572)], fill=(255, 255, 255, 45), width=1)
    footer_left = f"Source: {source_name} • Not financial advice" if source_name else "Not financial advice"
    _draw_footer(draw, channel_handle, footer_left)
    return img


def _render_movers_card(
    market: MarketSnapshot,
    headline: str,
    big_stat: str,
    channel_handle: str,
) -> Image.Image:
    """Evening template: diverging horizontal 24h bar chart + Biggest Mover spotlight."""
    img = Image.new("RGBA", (WIDTH, HEIGHT), BG)
    glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([-140, 260, 420, 760], fill=(16, 185, 129, 20))
    img.alpha_composite(glow)

    draw = ImageDraw.Draw(img)
    pad_x = 56
    _draw_top_bar(draw, channel_handle, "evening", market.fetched_at, pad_x)
    draw.line([(pad_x, 82), (WIDTH - pad_x, 82)], fill=BORDER, width=1)

    font_headline = _load_font(42, bold=True)
    font_label = _load_font(18, bold=True)
    font_small = _load_font(15, bold=True)
    font_price = _load_font(16, bold=False)
    font_spot = _load_font(56, bold=True)
    font_spot_sub = _load_font(22, bold=True)

    wrapped = textwrap.wrap((headline or "Daily Winners & Laggards").strip(), width=40)[:2]
    y_cursor = 104
    for line in wrapped:
        draw.text((pad_x, y_cursor), line, fill=TEXT, font=font_headline)
        y_cursor += 50

    # Left panel: horizontal diverging bar chart (up to 5 coins)
    chart_x, chart_y, chart_w, chart_h = pad_x, 224, 710, 336
    draw.rounded_rectangle(
        [chart_x, chart_y, chart_x + chart_w, chart_y + chart_h],
        radius=18,
        fill=PANEL,
        outline=BORDER,
        width=1,
    )
    draw.text((chart_x + 26, chart_y + 18), "24H PERFORMANCE", fill=MUTED, font=font_small)

    coins = sorted(market.coins[:5], key=lambda c: c.change_24h_pct, reverse=True)
    if coins:
        max_abs = max(max(abs(c.change_24h_pct) for c in coins), 1.5)
        axis_x = chart_x + 445
        half_bar_w = 155
        draw.line([(axis_x, chart_y + 52), (axis_x, chart_y + chart_h - 24)], fill=(71, 85, 105, 255), width=2)

        row_step = 54
        start_y = chart_y + 62
        for idx, coin in enumerate(coins):
            ry = start_y + idx * row_step
            positive = coin.change_24h_pct >= 0
            bar_color = GREEN if positive else RED
            sign = "+" if positive else ""

            draw.text((chart_x + 26, ry + 6), coin.symbol.upper(), fill=TEXT, font=font_label)
            draw.text((chart_x + 88, ry + 8), _format_price(coin.price_usd), fill=MUTED, font=font_price)

            bar_len = max(10, int((abs(coin.change_24h_pct) / max_abs) * half_bar_w))
            if positive:
                draw.rounded_rectangle([axis_x + 2, ry + 8, axis_x + 2 + bar_len, ry + 30], radius=6, fill=bar_color)
                draw.text((axis_x + 12 + bar_len, ry + 7), f"{sign}{coin.change_24h_pct:.2f}%", fill=GREEN, font=font_small)
            else:
                draw.rounded_rectangle([axis_x - 2 - bar_len, ry + 8, axis_x - 2, ry + 30], radius=6, fill=bar_color)
                pct_str = f"{coin.change_24h_pct:.2f}%"
                pb = draw.textbbox((0, 0), pct_str, font=font_small)
                draw.text((axis_x - 12 - bar_len - (pb[2] - pb[0]), ry + 7), pct_str, fill=RED, font=font_small)
    else:
        draw.text((chart_x + 26, chart_y + 150), "Market data unavailable", fill=MUTED, font=font_label)

    # Right panel: Biggest Mover spotlight + Fear & Greed
    spot_x = chart_x + chart_w + 24
    spot_w = WIDTH - pad_x - spot_x
    draw.rounded_rectangle(
        [spot_x, chart_y, spot_x + spot_w, chart_y + 206],
        radius=18,
        fill=PANEL,
        outline=BORDER,
        width=1,
    )
    draw.text((spot_x + 26, chart_y + 20), "BIGGEST MOVER", fill=ACCENT, font=font_small)

    mover: CoinQuote | None = market.top_mover()
    if mover is not None:
        m_pos = mover.change_24h_pct >= 0
        m_sign = "+" if m_pos else ""
        draw.text((spot_x + 26, chart_y + 52), mover.symbol.upper(), fill=TEXT, font=font_spot)
        draw.text(
            (spot_x + 26, chart_y + 122),
            f"{m_sign}{mover.change_24h_pct:.2f}% (24h)",
            fill=GREEN if m_pos else RED,
            font=font_spot_sub,
        )
        draw.text((spot_x + 26, chart_y + 158), _format_price(mover.price_usd), fill=MUTED, font=font_label)
    else:
        draw.text((spot_x + 26, chart_y + 92), big_stat or "N/A", fill=TEXT, font=font_label)

    # Fear & Greed mini-card below spotlight
    fg_y = chart_y + 226
    draw.rounded_rectangle(
        [spot_x, fg_y, spot_x + spot_w, chart_y + chart_h],
        radius=18,
        fill=PANEL,
        outline=BORDER,
        width=1,
    )
    fg = market.fear_greed
    draw.text((spot_x + 26, fg_y + 18), "FEAR & GREED", fill=MUTED, font=font_small)
    if fg is not None:
        fg_color = GREEN if fg.value >= 60 else (RED if fg.value <= 40 else AMBER)
        draw.text((spot_x + 26, fg_y + 46), f"{fg.value}/100", fill=fg_color, font=_load_font(34, bold=True))
        draw.text((spot_x + 170, fg_y + 56), fg.classification.upper(), fill=TEXT, font=font_small)
    else:
        draw.text((spot_x + 26, fg_y + 52), "Unavailable", fill=MUTED, font=font_label)

    _draw_footer(draw, channel_handle, "24h close comparison • Not financial advice")
    return img


def render_market_card(
    market: MarketSnapshot,
    mode: str,
    headline: str,
    subtitle: str = "",
    channel_handle: str = "@uptodatecrypto",
    output_path: Path = Path("output/market_card.png"),
    big_stat: str = "",
    source_name: str = "",
    article_image_bytes: bytes | None = None,
) -> Path:
    """Dispatch to the mode-specific visual card template and write a crisp PNG."""
    mode_key = (mode or "pulse").lower()
    if mode_key == "news":
        img = _render_news_hero_card(
            market=market,
            headline=headline,
            big_stat=big_stat,
            source_name=source_name,
            channel_handle=channel_handle,
            article_image_bytes=article_image_bytes,
        )
    elif mode_key == "evening":
        img = _render_movers_card(
            market=market,
            headline=headline,
            big_stat=big_stat,
            channel_handle=channel_handle,
        )
    else:
        img = _render_sparkline_card(
            market=market,
            mode=mode_key,
            headline=headline,
            big_stat=big_stat or subtitle,
            channel_handle=channel_handle,
        )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(output_path, format="PNG")
    return output_path
