"""Share-card images (Open Graph / X large cards), rendered on the server.

Each card is a 1200×630 PNG showing the insight, author, version and the
kinds of evidence available. Only public content is ever rendered. Text the
bundled Latin fonts cannot draw (for example CJK) falls back to a neutral
line, so a card never shows "tofu" boxes.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_DIR = Path(__file__).resolve().parent / "fonts"
SERIF = "SourceSerif4-Variable.ttf"
SANS = "Inter-Variable.ttf"

WIDTH, HEIGHT = 1200, 630
MARGIN = 72

BG = (250, 250, 247)
INK = (23, 24, 28)
INK_2 = (57, 60, 69)
MUTED = (98, 102, 111)
LINE = (228, 225, 216)
CHIP_BG = (243, 242, 237)
WARN = (135, 81, 10)
WARN_BG = (252, 242, 223)
ACCENT = (36, 67, 196)


@dataclass(frozen=True)
class Chip:
    text: str
    warn: bool = False


@lru_cache(maxsize=64)
def font(name: str, size: int, weight: int) -> ImageFont.FreeTypeFont:
    face = ImageFont.truetype(str(FONT_DIR / name), size)
    values = []
    for axis in face.get_variation_axes():
        label = axis["name"].decode() if isinstance(axis["name"], bytes) else str(axis["name"])
        if label.lower() == "weight":
            values.append(weight)
        elif label.lower().startswith("optical"):
            values.append(max(axis["minimum"], min(axis["maximum"], size * 0.75)))
        else:
            values.append(axis["default"])
    face.set_variation_by_axes(values)
    return face


@lru_cache(maxsize=4)
def _probe_font(name: str) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / name), 32)


def _glyph_pixels(name: str, ch: str) -> bytes:
    canvas = Image.new("L", (64, 64), 0)
    ImageDraw.Draw(canvas).text((12, 8), ch, font=_probe_font(name), fill=255)
    return canvas.tobytes()


@lru_cache(maxsize=4)
def _missing_glyph(name: str) -> bytes:
    # A private-use code point no Latin font maps: draws the font's ".notdef" box.
    return _glyph_pixels(name, "\U0010fffd")


@lru_cache(maxsize=2048)
def _has_glyph(name: str, ch: str) -> bool:
    pixels = _glyph_pixels(name, ch)
    return any(pixels) and pixels != _missing_glyph(name)


def can_render(text: str, name: str) -> bool:
    """True when every visible character has a real glyph in the font."""
    return all(ch.isspace() or _has_glyph(name, ch) for ch in set(text))


def _wrap(draw: ImageDraw.ImageDraw, text: str, face, max_width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=face) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
        # A single word longer than the line is broken by characters.
        while draw.textlength(word, font=face) > max_width:
            cut = len(word)
            while cut > 1 and draw.textlength(word[:cut], font=face) > max_width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current:
        lines.append(current)
    return lines


def _fit(draw, text: str, max_width: int, max_height: int):
    """Largest serif size whose wrapped text fits the box; ellipsize as a last resort."""
    for size in (64, 60, 56, 52, 48, 44, 40, 36, 33, 30):
        face = font(SERIF, size, 640)
        line_height = int(size * 1.22)
        lines = _wrap(draw, text, face, max_width)
        if len(lines) * line_height <= max_height:
            return face, lines, line_height
    max_lines = max(1, max_height // line_height)
    lines = lines[:max_lines]
    last = lines[-1]
    while last and draw.textlength(last + "…", font=face) > max_width:
        last = last[:-1].rstrip()
    lines[-1] = last + "…"
    return face, lines, line_height


def _brand(draw: ImageDraw.ImageDraw, site_name: str, domain: str) -> None:
    x, y = MARGIN, 58
    draw.rounded_rectangle((x, y, x + 40, y + 40), radius=10, fill=INK)
    draw.ellipse((x + 9, y + 9, x + 31, y + 31), outline=BG, width=3)
    draw.ellipse((x + 16, y + 16, x + 24, y + 24), fill=BG)
    name = site_name if can_render(site_name, SERIF) else "Discovery"
    draw.text((x + 56, y + 20), name, font=font(SERIF, 34, 700), fill=INK, anchor="lm")
    if domain:
        draw.text((WIDTH - MARGIN, y + 20), domain, font=font(SANS, 24, 500), fill=MUTED, anchor="rm")


def _footer(draw: ImageDraw.ImageDraw, byline: str, meta: str, chips: list[Chip]) -> None:
    top = 500
    draw.line((MARGIN, top, WIDTH - MARGIN, top), fill=LINE, width=2)
    by_font = font(SANS, 28, 600)
    meta_font = font(SANS, 22, 450)
    draw.text((MARGIN, top + 26), byline, font=by_font, fill=INK)
    draw.text((MARGIN, top + 70), meta, font=meta_font, fill=MUTED)

    left_limit = MARGIN + max(draw.textlength(byline, font=by_font), draw.textlength(meta, font=meta_font)) + 40
    chip_font = font(SANS, 22, 550)
    gap = 12
    # Chips arrive in priority order (data, code, weights, extras). When space
    # runs out, drop from the end so the most important evidence always shows.
    kept = list(chips)
    widths = [draw.textlength(c.text, font=chip_font) + 36 for c in kept]
    while kept and sum(widths) + gap * (len(kept) - 1) > (WIDTH - MARGIN) - left_limit:
        kept.pop()
        widths.pop()
    x = WIDTH - MARGIN - (sum(widths) + gap * max(0, len(kept) - 1))
    y0, y1 = top + 40, top + 84
    for chip, width in zip(kept, widths, strict=True):
        fill, outline, ink = (WARN_BG, (230, 200, 150), WARN) if chip.warn else (CHIP_BG, LINE, INK_2)
        draw.rounded_rectangle((x, y0, x + width, y1), radius=22, fill=fill, outline=outline, width=2)
        draw.text((x + width / 2, (y0 + y1) / 2), chip.text, font=chip_font, fill=ink, anchor="mm")
        x += width + gap


def _png(image: Image.Image) -> bytes:
    out = BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


def render_discovery_card(
    *, site_name: str, domain: str, insight: str, byline: str, meta: str, chips: list[Chip]
) -> bytes:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 10, HEIGHT), fill=ACCENT)
    _brand(draw, site_name, domain)
    text = (
        insight
        if can_render(insight, SERIF)
        else "A new discovery: open the link to read the finding and its evidence."
    )
    face, lines, line_height = _fit(draw, text, WIDTH - 2 * MARGIN, 300)
    block = len(lines) * line_height
    y = 150 + max(0, (300 - block) // 2)
    for line in lines:
        draw.text((MARGIN, y), line, font=face, fill=INK)
        y += line_height
    _footer(draw, byline, meta, chips)
    return _png(image)


def render_site_card(*, site_name: str, domain: str, tagline: str) -> bytes:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 10, HEIGHT), fill=ACCENT)
    _brand(draw, site_name, domain)
    text = tagline if can_render(tagline, SERIF) else "Share a finding, show the evidence."
    face, lines, line_height = _fit(draw, text, WIDTH - 2 * MARGIN, 300)
    y = 150 + max(0, (300 - len(lines) * line_height) // 2)
    for line in lines:
        draw.text((MARGIN, y), line, font=face, fill=INK)
        y += line_height
    _footer(
        draw,
        "Publish a finding with its data and models.",
        "No paper required · Anyone can download and check the evidence",
        [],
    )
    return _png(image)
