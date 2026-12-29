"""Image processing and map geometry, independent of Tk and Windows."""
from dataclasses import dataclass
from functools import lru_cache
from math import atan2, degrees, hypot, isfinite
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
DATA = ROOT / "data"
WEIGHTS = ROOT / "distance/code/yolo5/best.onnx"
# screen -> (side, margin, letter template number). Original map size 133%.
PROFILES = {
    (1366, 768): (329, 3, 0), (1440, 900): (384, 2, 1),
    (1680, 1050): (444, 2, 2), (1920, 1080): (456, 2, 3),
    (1920, 1200): (456, 2, 4), (2560, 1440): (605, 0, 5),
    (3440, 1440): (605, 0, 6), (3840, 2160): (900, 0, 7),
    (5120, 2880): (1196, 0, 8),
}


@dataclass(frozen=True)
class Region:
    x: int
    y: int
    side: int

    @property
    def box(self):
        return self.x, self.y, self.x + self.side, self.y + self.side

    def validate(self, screen):
        w, h = screen
        if not (0 <= self.x <= w - self.side and 0 <= self.y <= h - self.side
                and 120 <= self.side <= 4096):
            raise ValueError("Проверьте границы миникарты и размер от 120 до 4096 пикселей.")
        return self


def auto_region(screen):
    w, h = screen
    side, margin, _ = PROFILES.get(screen, (min(w, round(h * 0.42), 4096), 0, None))
    return Region(w - side - margin, h - side - margin, side).validate(screen)


@dataclass(frozen=True)
class Target:
    x: float
    y: float
    confidence: float
    edge: bool = False


@dataclass(frozen=True)
class Reading:
    player: Target
    marker: Target
    distance: float
    bearing: float


def measure(player, marker, metres_per_pixel):
    if not isfinite(metres_per_pixel) or metres_per_pixel <= 0:
        raise ValueError("Сначала задайте масштаб.")
    dx, north = marker.x - player.x, player.y - marker.y
    if not dx and not north:
        raise ValueError("Метка совпадает с танком. Азимут не определён.")
    return Reading(player, marker, hypot(dx, north) * metres_per_pixel,
                   degrees(atan2(dx, north)) % 360)


class NotFound(ValueError):
    pass


def player_arrows(rgb):
    """Find compact gold outlines joined to light cores at capture resolution."""
    side = len(rgb)
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    # Keep dimmed HUD icons too. The solid yellow squad diamonds lack a core.
    gold = cv2.inRange(hsv, (16, 83, 130), (28, 255, 255))
    light = cv2.inRange(hsv, (0, 0, 145), (180, 82, 255))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(gold | light)
    areas = stats[:, cv2.CC_STAT_AREA]
    candidates = []
    for i in np.flatnonzero((areas >= max(8, (.008*side)**2)) & (areas < (.032*side)**2)):
        if i == 0:
            continue
        x, y, w, h, area = map(int, stats[i])
        if not (.010*side <= min(w, h) and max(w, h) <= .036*side
                and min(w, h) >= .60*max(w, h) and .25 < area/(w*h) < .78):
            continue
        patch = np.s_[y:y+h, x:x+w]
        shape = labels[patch] == i
        fraction = np.count_nonzero(gold[patch][shape]) / area
        if not .36 <= fraction <= .90:
            continue
        # A player arrow has a dark stroke, even when drawn over a blue ally.
        border = (cv2.dilate(shape.astype(np.uint8), None) > 0) & ~shape
        if border.any() and (hsv[patch][:, :, 2][border] < 95).mean() >= .5:
            candidates.append((x + w/2, y + h/2))
    return candidates


def best_pair(rows, side, arrows):
    """YOLOv5 outputs xywh, objectness and three class probabilities at 480 px."""
    labels = rows[:, 5:].argmax(axis=1)
    scores = rows[:, 4] * rows[:, 5:].max(axis=1)
    valid = ((rows[:, :2] >= 0) & (rows[:, :2] < 480)).all(axis=1)
    positions = rows[:, :2] * (side / 480)
    # Both YOLO arrow classes also fire on allied aircraft. Only rank boxes
    # within four model pixels of a visually verified player icon.
    indices = np.flatnonzero(valid & (labels < 2) & (scores >= .12))
    matches = []
    for x, y in arrows:
        delta = positions[indices] - (x, y)
        near = indices[(delta**2).sum(axis=1) <= (side/120)**2]
        if near.size:
            i = near[scores[near].argmax()]
            px, py = positions[i]
            edge = min(x, y, side-x, side-y) < side*.05
            matches.append(Target(float((px+x)/2), float((py+y)/2), float(scores[i]), edge))
    if not matches:
        raise NotFound("Жёлтая стрелка игрока не найдена")
    if len(matches) > 1:
        raise NotFound("Несколько стрелок похожи на технику игрока")
    markers = np.flatnonzero(valid & (labels == 2) & (scores >= .25))
    if not markers.size:
        raise NotFound("Жёлтая метка не найдена")
    i = markers[scores[markers].argmax()]
    return matches[0], Target(*map(float, positions[i]), float(scores[i]))


class Detector:
    def __init__(self):
        cv2.setNumThreads(4)
        self.net = cv2.dnn.readNetFromONNX(np.frombuffer(WEIGHTS.read_bytes(), np.uint8))

    def detect(self, image):
        if image.width != image.height:
            raise ValueError("Нужен квадратный снимок миникарты.")
        pixels = np.asarray(image.convert("RGB"))
        arrows = player_arrows(pixels)
        if not arrows:
            raise NotFound("Жёлтая стрелка игрока не найдена")
        if image.width > 480:
            pixels = cv2.resize(pixels, (480, 480), interpolation=cv2.INTER_AREA)
        side = image.width
        player, marker = self._predict(pixels, side, arrows)
        try:
            mirrored = [(side-x, y) for x, y in arrows]
            mirror_player, mirror_marker = self._predict(cv2.flip(pixels, 1), side, mirrored)
        except NotFound:
            if min(player.confidence, marker.confidence) < .55:
                raise NotFound("Не удалось подтвердить метки. Повторите замер.") from None
        else:
            player = combine(player, mirror_player, side)
            if player.confidence < .25:
                raise NotFound("Не удалось подтвердить стрелку игрока")
            marker = combine(marker, mirror_marker, side)
        return player, ring_center(image, marker)

    def _predict(self, pixels, side, arrows):
        self.net.setInput(cv2.dnn.blobFromImage(pixels, 1 / 255, (480, 480)))
        return best_pair(self.net.forward()[0], side, arrows)


def combine(original, mirrored, side):
    """Cancel horizontal model bias only when both passes agree on the object."""
    x, y = side - mirrored.x, mirrored.y
    if hypot(x - original.x, y - original.y) > side * .009:
        raise NotFound("Метки неоднозначны. Повторите замер.")
    return Target((original.x+x)/2, (original.y+y)/2,
                  (original.confidence+mirrored.confidence)/2, original.edge or mirrored.edge)


def ring_center(image, marker):
    """Refine the yellow circular outline at the original capture resolution."""
    side = image.width
    radius = round(side * .035)
    left, top = int(marker.x) - radius, int(marker.y) - radius
    patch = image.crop((left, top, left+2*radius, top+2*radius)).convert("RGB")
    hsv = cv2.cvtColor(np.asarray(patch), cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, (22, 130, 120), (36, 255, 255))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    for contour in contours:
        if len(contour) < 8:
            continue
        (cx, cy), (a, b), _ = cv2.fitEllipse(contour)
        if not (side*.024 < min(a, b) and max(a, b) < side*.06 and min(a, b) > .87*max(a, b)):
            continue
        # OpenCV pixel indices refer to pixel centers. YOLO uses image boundaries.
        x, y = left + cx + .5, top + cy + .5
        if (hypot(x-marker.x, y-marker.y) < side*.004
                and cv2.contourArea(contour) > .68*a*b):
            return Target(x, y, marker.confidence)
    return marker


@lru_cache(maxsize=27)
def template(profile, letter):
    with Image.open(DATA / f"resolution_{profile}/{letter}letter.png") as img:
        return np.asarray(img.convert("L"))


def grid_spacing(image, screen=None):
    """Infer pixels per cell only from consistent, high-confidence row labels."""
    n = image.width
    if image.height != n or n < 120:
        raise ValueError("Нужен квадратный снимок миникарты.")
    ref, _, profile = PROFILES.get(screen, min(PROFILES.values(), key=lambda p: abs(p[0] - n)))
    # Normalize unfamiliar map sizes for the original templates.
    gray = np.asarray(image.convert("L").resize((ref, ref)))
    strip = gray[:, :ref // 10]
    hits = []
    for row, letter in ((0, "a"), (4, "e"), (6, "g")):
        glyph = template(profile, letter)
        response = cv2.matchTemplate(strip, glyph, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(response)
        if score >= 0.83:
            hits.append((row, x, y))
    if len(hits) >= 2:
        first, last = hits[0], hits[-1]
        step = (last[2] - first[2]) / (last[0] - first[0])
        if (ref / 24 < step < ref / 6
                and max(x for _, x, _ in hits) - min(x for _, x, _ in hits) <= max(2, ref / 180)
                and all(abs(y - first[2] - (row - first[0]) * step) <= max(2, step * .04)
                        for row, _, y in hits)):
            return step * n / ref
    raise ValueError("Не удалось распознать сетку. Отметьте два конца линейки вручную.")


def calibrate(metres, pixels):
    if not (isfinite(metres) and 0 < metres <= 9999 and isfinite(pixels) and pixels >= 5):
        raise ValueError("Введите длину линейки в метрах и проверьте выбранные точки.")
    return metres / pixels
