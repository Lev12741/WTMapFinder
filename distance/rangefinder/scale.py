"""Local recognition of the black scale bar and the printed distance above it."""
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .core import calibrate, grid_spacing


class ScaleError(ValueError):
    pass


@dataclass(frozen=True)
class Scale:
    metres: float
    pixels: float
    source: str

    @property
    def factor(self):
        return calibrate(self.metres, self.pixels)


def runs(mask):
    return np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0])).reshape(-1, 2)


def bars(gray):
    n = len(gray)
    # A thin, solid black line with a clear top edge. Skip the black HUD border.
    for y in range(int(.89 * n), int(.995 * n)):
        for left, right in runs(gray[y] < 12):
            if (n * .05 < right - left < n * .2 and left > n * .45 and right < n * .995
                    and ((gray[y+1, left:right] < 22).mean() > .95
                         or (gray[y-1, left:right] < 30).mean() > .95)
                    and (gray[y-1, left:right] < 14).mean() < .4):
                yield int(left), int(right), y


def ink(gray, left, right, y):
    """Estimate the local paper color behind the digits on nonuniform terrain."""
    n = len(gray)
    area = gray[y-round(n*.038):y, left:right]
    k = round(n * .011) | 1
    bg = cv2.morphologyEx(area, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    return np.clip(1 - area / np.maximum(bg, 1), 0, 1) * (bg > 21)


def normalize(glyph):
    y, x = np.where(glyph > .5)
    crop = glyph[y.min():y.max()+1, x.min():x.max()+1].astype(np.float32)
    pixels = cv2.resize(crop, (16, 24))
    vector = cv2.GaussianBlur(pixels, (3, 3), .65).ravel()
    vector -= vector.mean()
    return vector / max(np.linalg.norm(vector), 1e-6)


@lru_cache(maxsize=1)
def references():
    """Render local fonts once. No external OCR process or downloads."""
    refs = []
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for name in ("tahoma", "arial", "verdana", "segoeui", "trebuc", "calibri", "consola"):
        path = fonts / (name + ".ttf")
        if not path.exists():
            continue
        for size in (14, 18, 24, 34):
            try:
                font = ImageFont.truetype(str(path), size)
            except OSError:
                continue
            for digit in "0123456789":
                glyph = Image.new("L", (50, 50))
                ImageDraw.Draw(glyph).text((2, 0), digit, font=font, fill=255)
                refs.append(normalize(np.asarray(glyph) / 255))
    if not refs:
        raise ScaleError("Нет шрифтов для распознавания цифр.")
    # The HUD's 3 has a diagonal upper stroke, unlike most Windows fonts.
    three = Image.new("L", (16, 26))
    ImageDraw.Draw(three).line([(1, 2), (13, 2), (6, 11), (10, 11),
                                (13, 14), (13, 19), (10, 22), (6, 23), (1, 23)],
                               fill=255, width=3)
    small = Image.new("L", (16, 26))
    ImageDraw.Draw(small).line([(1, 2), (12, 2), (6, 10), (10, 10),
                                (13, 13), (13, 20), (10, 22), (6, 23), (1, 23)],
                               fill=255, width=4)
    return np.asarray(refs), np.stack([normalize(np.asarray(g) / 255) for g in (three, small)])


def read_number(area, threshold=.52):
    error = ScaleError("Цифры над линейкой не читаются.")
    bands = runs((area > threshold).sum(axis=1) >= 3)
    if not len(bands):
        raise error
    top, bottom = max(bands, key=lambda span: span[1] - span[0])
    h = bottom - top
    if h < max(7, len(area) * .45) or len(area) - bottom > h * .4:
        raise error
    text = area[top:bottom]
    parts = [(l, r) for l, r in runs((text > threshold).any(axis=0)) if r - l >= .22 * h]
    # Require the trailing metre symbol and a centered label. A clipped first
    # digit must not turn a four-digit distance into a three-digit one.
    if not 3 <= len(parts) <= 5:
        raise error
    unit, end = parts[-1]
    if (end - unit < .74 * h or unit - parts[-2][1] < .22 * h
            or abs(parts[0][0] + end - area.shape[1]) > .64 * h):
        raise error
    refs, three = references()
    number = ""
    for l, r in parts[:-1]:
        digit = text[:, l:r]
        if r-l > .91 * h or (digit > threshold).any(axis=1).sum() < .8 * h or digit.max() <= .5:
            raise error
        sample = normalize(digit)
        scores = (refs @ sample).reshape(-1, 10).max(axis=0)
        scores[3] = max(scores[3], (three @ sample).max())
        second, first = scores.argsort()[-2:]
        if scores[first] < .78 or scores[first] - scores[second] < .08:
            raise error
        number += str(first)
    if number.startswith("0"):
        raise error
    return int(number)


def automatic(image, screen=None):
    if image.width != image.height or image.width < 120:
        raise ScaleError("Нужен квадратный снимок миникарты.")
    gray = np.asarray(image.convert("L"))
    try:
        step = grid_spacing(image, screen)
    except ValueError:
        step = None
    results = []
    reason = "Линейка не найдена."
    for left, right, y in bars(gray):
        width = right - left
        if step is not None and abs(width - step) > max(2, .035 * step):
            if not results and reason == "Линейка не найдена.":
                reason = "Линейка и сетка не совпадают."
            continue
        area = ink(gray, left, right, y)
        candidates = set()
        for threshold in (.52, .43, .57, .62):
            try:
                candidates.add(read_number(area, threshold))
            except ScaleError as exc:
                reason = str(exc)
        if len(candidates) != 1:
            if candidates:
                reason = "Неоднозначные цифры."
            continue
        metres = candidates.pop()
        # The grid spans multiple cells, reducing single-pixel rounding error.
        results.append(Scale(metres, step or width, "сетка + линейка" if step else "линейка"))
    if len(results) != 1:
        raise ScaleError("Несколько линеек." if results else reason)
    return results[0]
