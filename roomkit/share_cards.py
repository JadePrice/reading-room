"""Deterministic split-screen social share cards (Open Graph, Twitter/X, square).

Generates 1200x630 / 1200x675 / 1200x1200 RGB PNG cards using Pillow with zero
extra dependencies and zero timestamps/non-deterministic metadata.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

SIZES: dict[str, tuple[int, int]] = {
    "og": (1200, 630),       # Facebook / LinkedIn / Google Discover / X summary_large_image
    "twitter": (1200, 675),  # 16:9 social widescreen
    "square": (1200, 1200),  # 1:1 square
}

# Parchment, editorial crimson, and ink palette.
BG_PARCHMENT = (0xF1, 0xEC, 0xDD)   # #F1ECDD
PANEL_MAT = (0xEE, 0xE7, 0xD7)      # #EEE7D7
PAPER_CARD = (0xFB, 0xF7, 0xEB)     # #FBF7EB
INK_PRIMARY = (0x23, 0x20, 0x1C)    # #23201C
INK_SECONDARY = (0x3D, 0x38, 0x32)  # #3D3832
CRIMSON = (0x8A, 0x2B, 0x1F)        # #8A2B1F
RULE = (0xDD, 0xD4, 0xC0)           # #DDD4C0
STACK_SHEET = (0xE4, 0xDC, 0xC8)    # #E4DCC8
SHEET_BORDER = (0xC8, 0xBF, 0xA8)   # #C8BFA8
DROP_SHADOW = (0xD8, 0xD0, 0xBE)    # #D8D0BE

_MAC_SERIF_BOLD = (
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
    "/Library/Fonts/Georgia Bold.ttf",
    "Georgia Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)
_MAC_SERIF_REG = (
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "/Library/Fonts/Georgia.ttf",
    "Georgia.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)
_MAC_SANS_BOLD = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
    "Georgia Bold.ttf",
)
_MAC_SANS_REG = (
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "Georgia.ttf",
)
_LINUX_SERIF_BOLD = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_LINUX_SERIF_REG = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/usr/share/fonts/TTF/DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
_LINUX_SANS_BOLD = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
)
_LINUX_SANS_REG = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
)


def share_asset_name(kind: str, slug: str, preset: str = "og") -> str:
    """Logical asset path for a generated share card PNG."""
    if preset not in SIZES:
        raise ValueError(f"unknown share card size preset: {preset!r}")
    suffix = "" if preset == "og" else f"-{preset}"
    return f"assets/share/{kind}-{slug}{suffix}.png"


def _clean_text(value: str) -> str:
    """Normalize whitespace and avoid em dashes in public card copy."""
    return " ".join((value or "").replace("\u2014", " - ").split())


def _ordered_pack_fonts(font_paths: Iterable[str | Path], bold: bool) -> list[str]:
    paths = [str(p) for p in font_paths if p]
    if not paths:
        return []
    bold_tokens = ("bold", "700", "600", "semibold")

    def is_bold(path: str) -> bool:
        name = Path(path).name.lower()
        return any(tok in name for tok in bold_tokens)

    preferred = [p for p in paths if is_bold(p) == bold]
    rest = [p for p in paths if is_bold(p) != bold]
    return preferred + rest


def _load_font(
    size: int,
    *,
    bold: bool = False,
    serif: bool = True,
    font_paths: Iterable[str | Path] = (),
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Resolve a TTF/OTF/TTC font cleanly from pack fonts, macOS, Linux DejaVu, or Pillow default."""
    if serif:
        sys_candidates = (_MAC_SERIF_BOLD + _LINUX_SERIF_BOLD) if bold else (_MAC_SERIF_REG + _LINUX_SERIF_REG)
    else:
        sys_candidates = (_MAC_SANS_BOLD + _LINUX_SANS_BOLD) if bold else (_MAC_SANS_REG + _LINUX_SANS_REG)
    candidates = [*_ordered_pack_fonts(font_paths, bold), *sys_candidates]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    return float(draw.textlength(text, font=font))


def _truncate_line(draw: ImageDraw.ImageDraw, line: str, font, max_width: int) -> str:
    ellipsis = "..."
    if _text_width(draw, line, font) <= max_width:
        return line
    words = line.split(" ")
    while len(words) > 1:
        words.pop()
        candidate = " ".join(words).rstrip(" ,;:-") + ellipsis
        if _text_width(draw, candidate, font) <= max_width:
            return candidate
    chars = line
    while len(chars) > 1 and _text_width(draw, chars + ellipsis, font) > max_width:
        chars = chars[:-1]
    return (chars.rstrip() + ellipsis) if chars else ellipsis


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    clean = _clean_text(text)
    if not clean:
        return []
    words = clean.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        trial = word if not current else f"{current} {word}"
        if _text_width(draw, trial, font) <= max_width:
            current = trial
            continue
        if current:
            lines.append(current)
            current = ""
        if _text_width(draw, word, font) <= max_width:
            current = word
            continue
        # Break an oversized token by character so nothing overflows horizontally.
        chunk = ""
        for ch in word:
            if chunk and _text_width(draw, chunk + ch, font) > max_width:
                lines.append(chunk)
                chunk = ch
            else:
                chunk += ch
        current = chunk
    if current:
        lines.append(current)
    return lines


def _fit_wrapped_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    max_height: int,
    *,
    start_size: int,
    min_size: int,
    max_lines: int,
    bold: bool = True,
    serif: bool = True,
    font_paths: Iterable[str | Path] = (),
) -> tuple[object, list[str], int]:
    """Step font size down until `text` fits inside `max_lines` and `max_height`."""
    clean = _clean_text(text)
    if not clean:
        font = _load_font(start_size, bold=bold, serif=serif, font_paths=font_paths)
        return font, [], int(start_size * 1.2)
    chosen = None
    for sz in range(start_size, min_size - 1, -2):
        font = _load_font(sz, bold=bold, serif=serif, font_paths=font_paths)
        line_h = max(sz + 4, round(sz * 1.18))
        lines = _wrap_text(draw, clean, font, max_width)
        if len(lines) <= max_lines and len(lines) * line_h <= max_height:
            return font, lines, line_h
        chosen = (font, lines, line_h)
    assert chosen is not None
    font, lines, line_h = chosen
    fit_lines = max(1, min(max_lines, max_height // max(1, line_h)))
    if len(lines) > fit_lines:
        kept = lines[:fit_lines]
        kept[-1] = _truncate_line(draw, kept[-1] + " " + lines[fit_lines], font, max_width)
        lines = kept
    return font, lines, line_h


def _open_image(data: bytes | None) -> Image.Image | None:
    if not data:
        return None
    try:
        with Image.open(BytesIO(data)) as im:
            im.load()
            return ImageOps.exif_transpose(im).convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _draw_monogram(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    box_size: int,
    site_name: str,
    font_paths: Iterable[str | Path],
) -> None:
    draw.rounded_rectangle(
        (x, y, x + box_size, y + box_size),
        radius=max(6, box_size // 10),
        fill=CRIMSON,
        outline=INK_PRIMARY,
        width=2,
    )
    words = [w for w in _clean_text(site_name).split(" ") if w]
    letters = (words[0][0] + words[1][0]).upper() if len(words) >= 2 else (_clean_text(site_name)[:2].upper() or "RR")
    font = _load_font(max(16, int(box_size * 0.44)), bold=True, serif=True, font_paths=font_paths)
    bbox = draw.textbbox((0, 0), letters, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = x + (box_size - tw) // 2 - bbox[0]
    ty = y + (box_size - th) // 2 - bbox[1]
    draw.text((tx, ty), letters, font=font, fill=PAPER_CARD)


def _paste_logo(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    logo: Image.Image | None,
    x: int,
    y: int,
    box_size: int,
    site_name: str,
    font_paths: Iterable[str | Path],
) -> None:
    if logo is None:
        _draw_monogram(canvas, draw, x, y, box_size, site_name, font_paths)
        return
    scale = min(box_size / max(1, logo.width), box_size / max(1, logo.height))
    nw = max(1, round(logo.width * scale))
    nh = max(1, round(logo.height * scale))
    resized = logo.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = x + (box_size - nw) // 2
    oy = y + (box_size - nh) // 2
    canvas.paste(resized, (ox, oy), mask=resized.getchannel("A"))


def _draw_stamp_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font,
    max_width: int,
) -> tuple[int, int]:
    """Draw a compact crimson pill badge and return (pill_width, pill_height)."""
    label = _truncate_line(draw, _clean_text(text).upper(), font, max(60, max_width - 20))
    bbox = draw.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 14, 8
    pw = min(max_width, tw + 2 * pad_x)
    ph = th + 2 * pad_y
    draw.rounded_rectangle((x, y, x + pw, y + ph), radius=4, fill=CRIMSON)
    tx = x + pad_x - bbox[0]
    ty = y + pad_y - bbox[1]
    draw.text((tx, ty), label, font=font, fill=PAPER_CARD)
    return pw, ph


def _draw_visual_panel(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    panel_rect: tuple[int, int, int, int],
    *,
    thumb: Image.Image | None,
    logo: Image.Image | None,
    stack: bool,
    site_name: str,
    stamp: str,
    font_paths: Iterable[str | Path],
) -> None:
    px0, py0, px1, py1 = panel_rect
    pw, ph = px1 - px0, py1 - py0
    margin_x = max(28, int(pw * 0.09))
    margin_y = max(28, int(ph * 0.07))
    avail_w = max(80, pw - 2 * margin_x)
    avail_h = max(80, ph - 2 * margin_y)

    if thumb is not None:
        mat_pad = 12
        stack_step_x, stack_step_y = 9, 8
        stack_layers = 2 if stack else 0
        reserve_x = stack_layers * stack_step_x + 6
        reserve_y = stack_layers * stack_step_y + 6
        max_img_w = max(40, avail_w - 2 * mat_pad - reserve_x)
        max_img_h = max(40, avail_h - 2 * mat_pad - reserve_y)

        scale = min(max_img_w / max(1, thumb.width), max_img_h / max(1, thumb.height))
        fit_w = max(1, round(thumb.width * scale))
        fit_h = max(1, round(thumb.height * scale))
        card_w = fit_w + 2 * mat_pad
        card_h = fit_h + 2 * mat_pad

        card_x = px0 + (pw - card_w - stack_layers * stack_step_x) // 2
        card_y = py0 + (ph - card_h - stack_layers * stack_step_y) // 2

        for layer in range(stack_layers, 0, -1):
            ox = card_x + layer * stack_step_x
            oy = card_y + layer * stack_step_y
            draw.rectangle(
                (ox, oy, ox + card_w, oy + card_h),
                fill=STACK_SHEET,
                outline=SHEET_BORDER,
                width=1,
            )

        # Subtle archival drop shadow behind the foreground sheet.
        draw.rectangle(
            (card_x + 4, card_y + 5, card_x + card_w + 4, card_y + card_h + 5),
            fill=DROP_SHADOW,
        )
        draw.rectangle(
            (card_x, card_y, card_x + card_w, card_y + card_h),
            fill=PAPER_CARD,
            outline=SHEET_BORDER,
            width=2,
        )

        resized = thumb.resize((fit_w, fit_h), Image.Resampling.LANCZOS)
        # Composite RGBA thumbnail onto PAPER_CARD so transparent margins stay parchment-white.
        backing = Image.new("RGBA", (fit_w, fit_h), (*PAPER_CARD, 255))
        backing.alpha_composite(resized)
        canvas.paste(backing.convert("RGB"), (card_x + mat_pad, card_y + mat_pad))
        return

    # Fallback split-screen brand panel when no thumbnail is available.
    card_w = min(avail_w, max(280, int(avail_w * 0.92)))
    card_h = min(avail_h, max(260, int(avail_h * 0.86)))
    card_x = px0 + (pw - card_w) // 2
    card_y = py0 + (ph - card_h) // 2

    draw.rectangle((card_x + 4, card_y + 5, card_x + card_w + 4, card_y + card_h + 5), fill=DROP_SHADOW)
    draw.rectangle((card_x, card_y, card_x + card_w, card_y + card_h), fill=PAPER_CARD, outline=SHEET_BORDER, width=2)

    logo_box = min(180, max(104, int(min(card_w, card_h) * 0.44)))
    name_font = _load_font(22 if pw < 600 else 26, bold=True, serif=True, font_paths=font_paths)
    name_lines = _wrap_text(draw, site_name, name_font, card_w - 40)[:2]
    name_h = len(name_lines) * 28
    stamp_clean = _clean_text(stamp)
    stamp_font = _load_font(13, bold=True, serif=False, font_paths=font_paths)
    stamp_h = 30 if stamp_clean else 0
    gap1 = 18
    gap2 = 14 if stamp_clean else 0
    total_h = logo_box + gap1 + name_h + gap2 + stamp_h

    cur_y = card_y + max(18, (card_h - total_h) // 2)
    _paste_logo(
        canvas,
        draw,
        logo,
        card_x + (card_w - logo_box) // 2,
        cur_y,
        logo_box,
        site_name,
        font_paths,
    )
    cur_y += logo_box + gap1
    for line in name_lines:
        lw = _text_width(draw, line, name_font)
        draw.text((card_x + (card_w - lw) / 2, cur_y), line, font=name_font, fill=INK_PRIMARY)
        cur_y += 28
    if stamp_clean:
        cur_y += gap2 - 4
        pill_label = _truncate_line(draw, stamp_clean.upper(), stamp_font, card_w - 56)
        bbox = draw.textbbox((0, 0), pill_label, font=stamp_font)
        tw = bbox[2] - bbox[0]
        pill_w = min(card_w - 36, tw + 22)
        _draw_stamp_pill(draw, card_x + (card_w - pill_w) // 2, cur_y, pill_label, stamp_font, card_w - 36)


def _render_card(
    *,
    title: str,
    stamp: str = "",
    years: str = "",
    subtitle: str = "",
    blurb: str = "",
    meta_line: str = "",
    site_name: str = "Reading Room",
    footer_label: str = "",
    logo_bytes: bytes | None = None,
    thumb_bytes: bytes | None = None,
    stack: bool = False,
    size: str = "og",
    font_paths: Iterable[str | Path] = (),
) -> bytes:
    if size not in SIZES:
        raise ValueError(f"unknown share card size preset: {size!r}")
    width, height = SIZES[size]
    square = width == height

    canvas = Image.new("RGB", (width, height), BG_PARCHMENT)
    draw = ImageDraw.Draw(canvas)

    logo = _open_image(logo_bytes)
    thumb = _open_image(thumb_bytes)

    if square:
        split_y = round(height * 0.54)
        text_rect = (0, 0, width, split_y)
        panel_rect = (0, split_y, width, height)
        draw.rectangle(panel_rect, fill=PANEL_MAT)
        draw.rectangle((0, 0, width, 6), fill=CRIMSON)
        draw.line((0, split_y, width, split_y), fill=RULE, width=2)
        pad_x, pad_top, pad_bottom = 60, 40, 26
        logo_box = 112
    else:
        split_x = round(width * 0.64)
        text_rect = (0, 0, split_x, height)
        panel_rect = (split_x, 0, width, height)
        draw.rectangle(panel_rect, fill=PANEL_MAT)
        draw.rectangle((0, 0, split_x, 5), fill=CRIMSON)
        draw.line((split_x, 0, split_x, height), fill=RULE, width=2)
        pad_x, pad_top, pad_bottom = 44, 32, 28
        logo_box = 108

    tx0, ty0, tx1, ty1 = text_rect
    content_w = (tx1 - tx0) - 2 * pad_x
    x0 = tx0 + pad_x
    y = ty0 + pad_top

    # Header: logo beside site wordmark, stamp pill, and years.
    _paste_logo(canvas, draw, logo, x0, y, logo_box, site_name, font_paths)
    hx = x0 + logo_box + 20
    hw = max(120, tx1 - pad_x - hx)

    wordmark_font = _load_font(36 if not square else 38, bold=True, serif=False, font_paths=font_paths)
    wordmark = _truncate_line(draw, _clean_text(site_name).upper() or "READING ROOM", wordmark_font, hw)
    draw.text((hx, y + 6), wordmark, font=wordmark_font, fill=INK_PRIMARY)

    pill_y = y + 56
    clean_stamp = _clean_text(stamp)
    clean_years = _clean_text(years)
    meta_x = hx
    if clean_stamp:
        # The badge is never cut short: step its type down until it fits beside the
        # years, then without them; the years go only when the badge needs the room.
        years_font = _load_font(28, bold=True, serif=False, font_paths=font_paths)
        years_room = (_text_width(draw, clean_years, years_font) + 14) if clean_years else 0
        stamp_label = clean_stamp.upper()
        fit = None
        for reserve in ((years_room, 0) if clean_years else (0,)):
            for sz in range(26, 17, -2):
                f = _load_font(sz, bold=True, serif=False, font_paths=font_paths)
                if _text_width(draw, stamp_label, f) + 28 <= hw - reserve:
                    fit = (f, reserve)
                    break
            if fit:
                break
        stamp_font, reserve = fit or (_load_font(18, bold=True, serif=False, font_paths=font_paths), 0)
        if clean_years and not reserve:
            clean_years = ""
        max_pill_w = hw - reserve
        pw_drawn, ph_drawn = _draw_stamp_pill(draw, hx, pill_y, clean_stamp, stamp_font, max(120, int(max_pill_w)))
        meta_x = hx + pw_drawn + 12
        years_y = pill_y + max(0, (ph_drawn - 32) // 2)
    else:
        years_y = pill_y + 2
    if clean_years and meta_x + 40 < tx1 - pad_x:
        years_font = _load_font(28, bold=True, serif=False, font_paths=font_paths)
        years_txt = _truncate_line(draw, clean_years, years_font, (tx1 - pad_x) - meta_x)
        draw.text((meta_x, years_y), years_txt, font=years_font, fill=INK_SECONDARY)

    # Bottom strip geometry.
    clean_meta = _clean_text(meta_line)
    clean_footer = _clean_text(footer_label)
    has_bottom = bool(clean_meta or clean_footer)
    bottom_h = (64 if (clean_meta and clean_footer) else 32) if has_bottom else 0
    footer_top = ty1 - pad_bottom - bottom_h
    if has_bottom:
        draw.line((x0, footer_top - 12, x0 + content_w, footer_top - 12), fill=RULE, width=1)
        by = footer_top
        if clean_meta:
            meta_font = _load_font(22, bold=False, serif=False, font_paths=font_paths)
            meta_txt = _truncate_line(draw, clean_meta, meta_font, content_w)
            draw.text((x0, by), meta_txt, font=meta_font, fill=INK_SECONDARY)
            by += 32
        if clean_footer:
            footer_font = _load_font(22, bold=True, serif=False, font_paths=font_paths)
            footer_txt = _truncate_line(draw, clean_footer, footer_font, content_w)
            draw.text((x0, by), footer_txt, font=footer_font, fill=CRIMSON)

    # Middle zone: wrapped title + optional subtitle + optional blurb excerpt.
    body_top = y + logo_box + 22
    body_bottom = (footer_top - 24) if has_bottom else (ty1 - pad_bottom)
    body_h = max(80, body_bottom - body_top)

    clean_sub = _clean_text(subtitle)
    clean_blurb = _clean_text(blurb)
    sub_reserve = 44 if clean_sub else 0
    blurb_reserve = 80 if clean_blurb else 0
    title_max_h = max(64, body_h - sub_reserve - blurb_reserve)

    title_font, title_lines, title_lh = _fit_wrapped_text(
        draw,
        title,
        content_w,
        title_max_h,
        start_size=58 if not square else 60,
        min_size=34,
        max_lines=3,
        bold=True,
        serif=True,
        font_paths=font_paths,
    )
    cy = body_top
    for line in title_lines:
        draw.text((x0, cy), line, font=title_font, fill=INK_PRIMARY)
        cy += title_lh

    if clean_sub and cy + 34 <= body_bottom:
        cy += 10
        sub_font, sub_lines, sub_lh = _fit_wrapped_text(
            draw,
            clean_sub,
            content_w,
            max(26, body_bottom - cy - (36 if clean_blurb else 0)),
            start_size=28,
            min_size=22,
            max_lines=2 if not clean_blurb else 1,
            bold=True,
            serif=False,
            font_paths=font_paths,
        )
        for line in sub_lines:
            draw.text((x0, cy), line, font=sub_font, fill=CRIMSON)
            cy += sub_lh

    if clean_blurb and cy + 36 <= body_bottom:
        cy += 8
        blurb_font, blurb_lines, blurb_lh = _fit_wrapped_text(
            draw,
            clean_blurb,
            content_w,
            body_bottom - cy,
            start_size=27,
            min_size=22,
            max_lines=3,
            bold=False,
            serif=True,
            font_paths=font_paths,
        )
        for line in blurb_lines:
            draw.text((x0, cy), line, font=blurb_font, fill=INK_SECONDARY)
            cy += blurb_lh

    _draw_visual_panel(
        canvas,
        draw,
        panel_rect,
        thumb=thumb,
        logo=logo,
        stack=stack,
        site_name=site_name,
        stamp=clean_stamp,
        font_paths=font_paths,
    )

    out = BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


def render_collection_card(
    title: str,
    *,
    stamp: str = "",
    years: str = "",
    count_label: str = "",
    blurb: str = "",
    site_name: str = "Reading Room",
    footer_label: str = "",
    logo_bytes: bytes | None = None,
    thumb_bytes: bytes | None = None,
    stack: bool = True,
    size: str = "og",
    font_paths: Iterable[str | Path] = (),
) -> bytes:
    """Render a split-screen social share card PNG for a collection page."""
    return _render_card(
        title=title,
        stamp=stamp,
        years=years,
        subtitle=count_label,
        blurb=blurb,
        site_name=site_name,
        footer_label=footer_label,
        logo_bytes=logo_bytes,
        thumb_bytes=thumb_bytes,
        stack=stack,
        size=size,
        font_paths=font_paths,
    )


def render_document_card(
    title: str,
    *,
    collection_label: str = "",
    stamp: str = "",
    agency: str = "",
    date: str = "",
    site_name: str = "Reading Room",
    footer_label: str = "",
    logo_bytes: bytes | None = None,
    thumb_bytes: bytes | None = None,
    size: str = "og",
    font_paths: Iterable[str | Path] = (),
) -> bytes:
    """Render a split-screen social share card PNG for a single document page."""
    meta_parts = [_clean_text(x) for x in (agency, date) if _clean_text(x)]
    return _render_card(
        title=title,
        stamp=stamp,
        subtitle=collection_label,
        meta_line=" · ".join(meta_parts),
        site_name=site_name,
        footer_label=footer_label,
        logo_bytes=logo_bytes,
        thumb_bytes=thumb_bytes,
        stack=False,
        size=size,
        font_paths=font_paths,
    )


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a split-screen roomkit social share card PNG.")
    parser.add_argument("--kind", choices=("collection", "document"), required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--stamp", default="")
    parser.add_argument("--years", default="")
    parser.add_argument("--count", default="")
    parser.add_argument("--blurb", default="")
    parser.add_argument("--collection", default="")
    parser.add_argument("--agency", default="")
    parser.add_argument("--date", default="")
    parser.add_argument("--site-name", default="Reading Room")
    parser.add_argument("--footer", default="")
    parser.add_argument("--logo", type=Path)
    parser.add_argument("--thumb", type=Path)
    parser.add_argument("--size", choices=tuple(SIZES), default="og")
    parser.add_argument("--no-stack", action="store_true")
    parser.add_argument("--font", action="append", default=[], type=Path)
    args = parser.parse_args(argv)

    logo_bytes = args.logo.read_bytes() if args.logo else None
    thumb_bytes = args.thumb.read_bytes() if args.thumb else None
    if args.kind == "collection":
        png = render_collection_card(
            args.title,
            stamp=args.stamp,
            years=args.years,
            count_label=args.count,
            blurb=args.blurb,
            site_name=args.site_name,
            footer_label=args.footer,
            logo_bytes=logo_bytes,
            thumb_bytes=thumb_bytes,
            stack=not args.no_stack,
            size=args.size,
            font_paths=args.font,
        )
    else:
        png = render_document_card(
            args.title,
            collection_label=args.collection,
            stamp=args.stamp,
            agency=args.agency,
            date=args.date,
            site_name=args.site_name,
            footer_label=args.footer,
            logo_bytes=logo_bytes,
            thumb_bytes=thumb_bytes,
            size=args.size,
            font_paths=args.font,
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(png)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
