"""1200x630 link-preview image per race and sprint: the predicted podium, and the result once it's in."""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

from f1pred.web import data

FONTS = Path(__file__).parent / "fonts"
SIZE = (1200, 630)
BG, PANEL, INK, INK_2, INK_3, ACCENT = "#0a0a0d", "#15151b", "#f4f4f6", "#b8b8c4", "#7d7d8b", "#e10600"
PAD = 64


def _font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / f"ChakraPetch-{weight}.ttf"), size)


def _fit(draw: ImageDraw.ImageDraw, text: str, weight: str, size: int, width: int) -> ImageFont.FreeTypeFont:
    font = _font(weight, size)
    while size > 24 and draw.textlength(text, font=font) > width:
        size -= 4
        font = _font(weight, size)
    return font


def wordmark(draw: ImageDraw.ImageDraw, at: tuple[int, int], size: int) -> None:
    font = _font("Bold", size)
    draw.text(at, "PARC", font=font, fill=INK)
    draw.text((at[0] + draw.textlength("PARC ", font=font), at[1]), "FERMÉ", font=font, fill=ACCENT)


def icon(size: int) -> Image.Image:
    img = Image.new("RGB", (size, size), BG)
    draw = ImageDraw.Draw(img)
    font = _font("Bold", round(size * 0.62))
    x = (size - draw.textlength("PF", font=font)) / 2
    y = size / 2
    draw.text((x, y), "P", font=font, fill=INK, anchor="lm")
    draw.text((x + draw.textlength("P", font=font), y), "F", font=font, fill=ACCENT, anchor="lm")
    return img


def render(race: data.Race) -> Image.Image:
    img = Image.new("RGB", SIZE, BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, SIZE[0], 10], fill=ACCENT)

    wordmark(draw, (PAD, 40), 38)
    eyebrow = f"{'SPRINT · ' if race.is_sprint else ''}ROUND {race.rnd} · {race.season}"
    draw.text((SIZE[0] - PAD, 52), eyebrow, font=_font("Medium", 26), fill=INK_3, anchor="ra")

    name = (race.name.replace(" Grand Prix", " Sprint") if race.is_sprint else race.name).upper()
    draw.text((PAD, 104), name, font=_fit(draw, name, "Bold", 84, SIZE[0] - 2 * PAD), fill=INK)

    gap, top, bottom = 24, 270, 500
    width = (SIZE[0] - 2 * PAD - 2 * gap) // 3
    for i, row in enumerate(race.podium):
        x = PAD + i * (width + gap)
        draw.rectangle([x, top, x + width, bottom], fill=PANEL)
        draw.rectangle([x, top, x + width, top + 8], fill=row.color)
        draw.text((x + 24, top + 26), f"P{row.pos}", font=_font("Medium", 26), fill=INK_3)
        draw.text((x + 24, top + 52), row.code, font=_font("Bold", 76), fill=INK)
        draw.text((x + 24, top + 150), f"{row.win:.{race.podium_digits}f}% to win" if race.podium_digits else f"{data.chance(row.win)} to win", font=_font("Bold", 32), fill=INK_2)
        if row.finish:
            draw.text((x + 24, top + 190), row.finish_text, font=_font("Medium", 24), fill=INK_3)

    if race.verdict is not None:
        foot = race.verdict.lines[0]
        if race.winner and not race.pick_hit:
            foot += f" · {race.winner} won"
    else:
        foot = f"Favourite {race.favourite.code} at {data.chance(race.favourite.win)} · result pending"
    draw.text((PAD, 532), foot, font=_fit(draw, foot, "Bold", 34, SIZE[0] - 2 * PAD), fill=INK)
    return img


def render_review(review: data.Review) -> Image.Image:
    img = Image.new("RGB", SIZE, BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, SIZE[0], 10], fill=ACCENT)
    wordmark(draw, (PAD, 40), 38)
    draw.text((SIZE[0] - PAD, 52), f"{review.races} RACES", font=_font("Medium", 26), fill=INK_3, anchor="ra")
    draw.text((PAD, 104), f"{review.year} IN REVIEW", font=_font("Bold", 92), fill=INK)

    f = review.full
    stats = [(f"{review.picks}/{review.races}", "winners picked", f"grid order {review.grid_picks}/{review.races}"),
             (f"{f.podium[0]:.0f}%", "podium spots called", f"grid order {f.podium[1]:.0f}%"),
             (f"{f.spearman[0]:.2f}", "order match", f"grid order {f.spearman[1]:.2f}")]
    gap, top, bottom = 24, 260, 500
    width = (SIZE[0] - 2 * PAD - 2 * gap) // 3
    for i, (big, label, sub) in enumerate(stats):
        x = PAD + i * (width + gap)
        draw.rectangle([x, top, x + width, bottom], fill=PANEL)
        draw.rectangle([x, top, x + width, top + 8], fill=ACCENT)
        draw.text((x + 24, top + 40), big, font=_font("Bold", 84), fill=INK)
        draw.text((x + 24, top + 150), label, font=_font("Bold", 30), fill=INK_2)
        if sub:
            draw.text((x + 24, top + 190), sub, font=_font("Medium", 24), fill=INK_3)

    foot = "Every call made from qualifying data only"
    draw.text((PAD, 532), foot, font=_fit(draw, foot, "Bold", 34, SIZE[0] - 2 * PAD), fill=INK)
    return img


def save_review(review: data.Review, path: Path, previous: Path | None = None) -> Path:
    f = review.full
    key = hashlib.sha1(repr((review.year, review.races, review.picks, review.grid_picks, f.podium, f.spearman)).encode()).hexdigest()
    return save_png(lambda: render_review(review), key, path, previous)


def _inputs(race: data.Race) -> str:
    podium = [(r.pos, r.code, r.color, r.win, r.finish, r.finish_text) for r in race.podium]
    verdict = race.verdict.lines[0] if race.verdict is not None else None
    fav = (race.favourite.code, race.favourite.win)
    parts = (race.season, race.rnd, race.name, podium, verdict, race.winner, fav) + (("sprint",) if race.is_sprint else ())
    return hashlib.sha1(repr(parts).encode()).hexdigest()


def _unchanged(previous: Path | None, key: str) -> bool:
    if previous is None or not previous.is_file():
        return False
    with Image.open(previous) as img:
        return img.info.get("inputs") == key


def save_png(img_fn, key: str, path: Path, previous: Path | None = None) -> Path:
    """Write a PNG tagged with its inputs; reuse the previous file's bytes when they match.

    PNG text rendering differs a little between machines, so comparing pixels would churn.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if _unchanged(previous, key):
        shutil.copyfile(previous, path)
        return path
    meta = PngImagePlugin.PngInfo()
    meta.add_text("inputs", key)
    img_fn().save(path, "PNG", optimize=True, pnginfo=meta)
    return path


def save(race: data.Race, path: Path, previous: Path | None = None) -> Path:
    return save_png(lambda: render(race), _inputs(race), path, previous)


def save_icon(size: int, path: Path, previous: Path | None = None) -> Path:
    return save_png(lambda: icon(size), f"icon-{size}", path, previous)
