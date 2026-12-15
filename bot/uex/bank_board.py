"""The Org Bank's pinned board, drawn as one picture (bot/cogs/bank.py posts it).

Dark navy and gold: the balance in big gold figures with a 30-day balance line under it, a podium
of round profile pictures for the top 3 (gold, silver, bronze rings) with 4th and 5th beside it,
and the latest deposits, each with its depositor's picture. Fonts are the DejaVu faces matplotlib
ships, so the Pi needs nothing extra; a picture that's missing becomes a coloured initial.
"""
from __future__ import annotations

import io
import os
import unicodedata
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

WIDTH = 1200
BG = (13, 20, 32)
PANEL = (20, 30, 46)
GOLD, GOLD_DIM = (240, 201, 74), (201, 162, 39)
SILVER, BRONZE = (192, 199, 212), (194, 122, 69)
TEXT, MUTED, FAINT = (232, 236, 244), (139, 147, 167), (93, 103, 128)
ITEMS_BLUE = (159, 179, 217)
LINE = (31, 42, 61)
AVATAR_COLOURS = [(122, 62, 157), (45, 125, 107), (163, 84, 42), (59, 94, 168), (138, 53, 80), (90, 110, 50)]


@dataclass
class Person:
    user_id: int
    name: str
    xp: int = 0
    rank: str | None = None


@dataclass
class Deposit:
    user_id: int | None
    name: str
    what: str          # "donation", "12 SCU Quantainium", "gold run (4 crew)"
    amount: int
    items: bool        # given as items (valued), not aUEC


@dataclass
class BoardData:
    balance: int
    items: int
    history: list[int]          # the balance at the end of each of the last days, oldest first
    top: list[Person]
    recent: list[Deposit]
    server: str = "Star Tech Dynamics"


def _fonts_dir() -> str:
    import matplotlib
    return os.path.join(matplotlib.get_data_path(), "fonts", "ttf")


_FONTS: dict[tuple[bool, int], ImageFont.FreeTypeFont] = {}


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    key = (bold, size)
    if key not in _FONTS:
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        _FONTS[key] = ImageFont.truetype(os.path.join(_fonts_dir(), name), size)
    return _FONTS[key]


def clean(text: str) -> str:
    """Drop what the font can't draw (emoji, symbols), and squeeze the spaces."""
    kept = "".join(ch for ch in text if unicodedata.category(ch) not in ("So", "Cs", "Co", "Cn") and ord(ch) < 0x2E80)
    return " ".join(kept.split())


def fit(draw: ImageDraw.ImageDraw, text: str, face, width: int) -> str:
    text = clean(text) or "Member"
    if draw.textlength(text, font=face) <= width:
        return text
    while text and draw.textlength(text + "…", font=face) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _initial_avatar(user_id: int | None, name: str, size: int) -> Image.Image:
    colour = AVATAR_COLOURS[(user_id or 0) % len(AVATAR_COLOURS)]
    image = Image.new("RGB", (size, size), colour)
    draw = ImageDraw.Draw(image)
    letter = (clean(name)[:1] or "?").upper()
    face = font(int(size * 0.45), bold=True)
    draw.text((size / 2, size / 2), letter, font=face, fill=TEXT, anchor="mm")
    return image


def _round(picture: bytes | None, user_id: int | None, name: str, size: int) -> Image.Image:
    """A round picture `size` across, from image bytes, else a coloured initial."""
    image = None
    if picture:
        try:
            image = Image.open(io.BytesIO(picture)).convert("RGB").resize((size, size), Image.LANCZOS)
        except Exception:
            image = None
    if image is None:
        image = _initial_avatar(user_id, name, size)
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(image, (0, 0), mask.resize((size, size), Image.LANCZOS))
    return out


def _avatar(canvas: Image.Image, centre: tuple[int, int], size: int, picture: bytes | None, user_id: int | None,
            name: str, ring: tuple[int, int, int] | None = None, ring_width: int = 0) -> None:
    x, y = centre
    if ring:
        outer = size + ring_width * 2
        ImageDraw.Draw(canvas).ellipse((x - outer / 2, y - outer / 2, x + outer / 2, y + outer / 2), fill=ring)
    disc = _round(picture, user_id, name, size)
    canvas.paste(disc, (int(x - size / 2), int(y - size / 2)), disc)


def _label(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, colour=MUTED, size: int = 19) -> None:
    """A small spaced-out capitals label."""
    draw.text(xy, " ".join(text.upper()), font=font(size, bold=True), fill=colour)


def _chart(canvas: Image.Image, box: tuple[int, int, int, int], history: list[int]) -> None:
    x0, y0, x1, y1 = box
    low, high = min(history), max(history)
    span = (high - low) or max(1, abs(high)) or 1
    pad = (y1 - y0) * 0.12
    points = [(x0 + (x1 - x0) * i / max(1, len(history) - 1),
               y1 - pad - (y1 - y0 - 2 * pad) * ((v - low) / span if high != low else 0.5))
              for i, v in enumerate(history)]
    shade = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(shade).polygon(points + [(x1, y1), (x0, y1)], fill=GOLD_DIM + (40,))
    canvas.alpha_composite(shade)
    draw = ImageDraw.Draw(canvas)
    draw.line(points, fill=GOLD, width=4, joint="curve")
    lx, ly = points[-1]
    draw.ellipse((lx - 7, ly - 7, lx + 7, ly + 7), fill=GOLD)


PODIUM = [  # place -> (centre x, avatar size, block height, ring)
    (1, 900, 132, 96, GOLD),
    (2, 755, 104, 64, SILVER),
    (3, 1045, 96, 44, BRONZE),
]


def render(data: BoardData, pictures: dict[int, bytes | None], icon: bytes | None = None) -> bytes:
    """The board as PNG bytes. `pictures`: user_id -> their profile picture's bytes (or None)."""
    rows = len(data.recent)
    height = 640 + (60 + 54 * rows if rows else 0) + 30
    canvas = Image.new("RGBA", (WIDTH, height), BG + (255,))
    draw = ImageDraw.Draw(canvas)

    # header
    _avatar(canvas, (66, 58), 56, icon, 0, data.server, ring=GOLD_DIM, ring_width=4)
    _label(draw, (112, 44), f"{data.server} · Org Bank", colour=GOLD_DIM, size=24)
    draw.line((40, 104, WIDTH - 40, 104), fill=LINE, width=2)

    # balance and its line
    _label(draw, (40, 130), "Balance")
    figure = f"{data.balance:,}"
    big = font(76 if len(figure) <= 11 else 60, bold=True)
    draw.text((38, 160), figure, font=big, fill=GOLD)
    draw.text((44 + draw.textlength(figure, font=big), 160 + big.size - 40), "aUEC", font=font(32, bold=True), fill=GOLD_DIM)
    if data.items:
        draw.text((40, 258), f"+ {data.items:,} aUEC in donated items", font=font(24), fill=MUTED)
    if len(data.history) >= 2:
        _chart(canvas, (40, 320, 580, 500), data.history)
        draw = ImageDraw.Draw(canvas)
        draw.text((40, 510), f"Balance, last {len(data.history) - 1} days", font=font(18), fill=FAINT)

    # the podium
    _label(draw, (640, 130), "Top contributors")
    base = 560
    if not data.top:
        draw.text((900, 360), "Nobody yet: be the first", font=font(26), fill=MUTED, anchor="mm")
    for place, cx, size, block, ring in PODIUM:
        if place > len(data.top):
            continue
        person = data.top[place - 1]
        top = base - block
        draw.rounded_rectangle((cx - 62, top, cx + 62, base), radius=8,
                               fill=(36, 49, 74) if place == 1 else PANEL)
        draw.text((cx, top + block / 2), str(place), font=font(34 if place == 1 else 28, bold=True), fill=ring, anchor="mm")
        draw.text((cx, top - 20), fit(draw, person.rank or "", font(17, bold=True), 150), font=font(17, bold=True),
                  fill=GOLD_DIM, anchor="mm")
        draw.text((cx, top - 44), f"{person.xp:,} XP", font=font(19), fill=MUTED, anchor="mm")
        face = font(24 if place == 1 else 21, bold=True)
        draw.text((cx, top - 72), fit(draw, person.name, face, 150), font=face,
                  fill=GOLD if place == 1 else TEXT, anchor="mm")
        _avatar(canvas, (cx, int(top - 98 - size / 2)), size, pictures.get(person.user_id), person.user_id,
                person.name, ring=ring, ring_width=6)
        draw = ImageDraw.Draw(canvas)
    for index, person in enumerate(data.top[3:5]):
        x = 645 + index * 262
        _avatar(canvas, (x + 22, 602), 44, pictures.get(person.user_id), person.user_id, person.name)
        draw = ImageDraw.Draw(canvas)
        draw.text((x + 54, 602), f"{index + 4}", font=font(22, bold=True), fill=MUTED, anchor="lm")
        top_line = 582 if person.rank else 591
        draw.text((x + 78, top_line), fit(draw, person.name, font(21, bold=True), 175), font=font(21, bold=True),
                  fill=TEXT, anchor="lm")
        draw.text((x + 78, top_line + 23), f"{person.xp:,} XP", font=font(16), fill=MUTED, anchor="lm")
        if person.rank:
            draw.text((x + 78, top_line + 43), fit(draw, person.rank, font(15, bold=True), 175), font=font(15, bold=True),
                      fill=GOLD_DIM, anchor="lm")

    # latest deposits
    if rows:
        y = 650
        draw.line((40, y, WIDTH - 40, y), fill=LINE, width=2)
        _label(draw, (40, y + 18), "Latest deposits")
        y += 60
        for deposit in data.recent:
            mid = y + 24
            _avatar(canvas, (60, mid), 40, pictures.get(deposit.user_id or 0), deposit.user_id, deposit.name)
            draw = ImageDraw.Draw(canvas)
            amount = f"{deposit.amount:,} in items" if deposit.items else f"+{deposit.amount:,}"
            amount_face = font(24, bold=True)
            draw.text((WIDTH - 40, mid), amount, font=amount_face, fill=ITEMS_BLUE if deposit.items else GOLD, anchor="rm")
            room = WIDTH - 40 - draw.textlength(amount, font=amount_face) - 30 - 96
            who = fit(draw, deposit.name, font(23, bold=True), int(room * 0.45))
            draw.text((96, mid), who, font=font(23, bold=True), fill=TEXT, anchor="lm")
            left = 96 + draw.textlength(who, font=font(23, bold=True))
            draw.text((left + 12, mid), fit(draw, f"· {deposit.what}", font(22), int(room - (left - 96) - 12)),
                      font=font(22), fill=MUTED, anchor="lm")
            if deposit is not data.recent[-1]:
                draw.line((96, y + 52, WIDTH - 40, y + 52), fill=LINE, width=1)
            y += 54

    out = io.BytesIO()
    canvas.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()
