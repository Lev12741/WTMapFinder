"""Match a north-up minimap to a local level and measure terrain elevation."""
from dataclasses import dataclass
import json
import logging
from math import hypot

import cv2
import numpy as np

from .core import ROOT
from .terrain_data import Decoder, MapPack, game_folder, levels, height_info, read_heights


def map_title(name):
    return {
        "avg_greece": "Греция", "avg_poland": "Польша", "avg_berlin": "Берлин",
        "avg_poland_snow": "Польша (зима)", "avg_rheinland": "Рейнланд",
        "avg_rheinland_snow": "Рейнланд (зима)", "avg_breslau": "Бреслау",
        "avg_eastern_europe": "Восточная Европа", "avg_iberian_castle": "Иберийский замок",
        "avg_northern_india": "Северная Индия", "avg_tunisia_desert": "Тунис",
        "avg_hurtgen": "Хюртгенский лес",
    }.get(name, name.removeprefix("avg_").replace("_", " ").title())


@dataclass(frozen=True)
class Relief:
    name: str
    player: float
    marker: float
    horizontal: float

    @property
    def difference(self):
        return self.marker - self.player

    @property
    def delta_text(self):
        diff = round(self.difference)
        return f"{diff:+d} м" if diff else "0 м"

    @property
    def distance(self):
        return hypot(self.horizontal, self.difference)


@dataclass(frozen=True)
class Alignment:
    name: str
    # Pixel centers in the unscaled minimap -> fraction of tank map image.
    left: float
    top: float
    per_pixel: float
    quality: float

    def world(self, point, bounds):
        u = self.left + point.x*self.per_pixel
        v = self.top + point.y*self.per_pixel
        if not (0 <= u <= 1 and 0 <= v <= 1):
            raise ValueError("Точка вне танковой карты")
        x0, y0, x1, y1 = bounds
        return x0 + u*(x1-x0), y1 - v*(y1-y0)


def elevation(grid, info, point):
    """HM2 starts at its SW corner. read_heights returns rows from north to south."""
    step, width, height, x0, y0 = info
    x = (point[0]-x0)/step
    y = height-1-(point[1]-y0)/step
    if not (0 <= x < width-1 and 0 <= y < height-1):
        raise ValueError("Точка за пределами рельефа")
    a, b = int(x), int(y)
    dx, dy = x-a, y-b
    row0, row1 = grid[b:b+2, a:a+2]
    return float((1-dy)*((1-dx)*row0[0]+dx*row0[1]) + dy*((1-dx)*row1[0]+dx*row1[1]))


def clean_map(image):
    rgb = np.asarray(image.convert("RGB"))
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    sat, val = hsv[:, :, 1], hsv[:, :, 2]
    icons = ((sat > 150) & (val > 125)) | (val < 22)
    if np.mean(val > 244) < .15:
        icons |= val > 244
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    mask = cv2.dilate(icons.astype(np.uint8), None)
    if mask.mean() > .58 or gray.std() < 3:
        raise ValueError("Слишком мало деталей карты")
    return cv2.inpaint(gray, mask, 4, cv2.INPAINT_NS)


def detail(gray, sigma):
    # Local contrast survives brightness changes and most of the view cone.
    a = gray.astype(np.float32)
    return np.clip(a-cv2.GaussianBlur(a, (0, 0), sigma), -11, 11)


def best_offset(image, template):
    response = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
    _, peak, _, (x, y) = cv2.minMaxLoc(response)
    return peak, x, y


def refine(name, query, ref, expected, x0, y0, original):
    """Confirm independently matched patches over a wide area of the screenshot."""
    size = len(query)
    pad, tile = round(size*.065), round(size*.16)
    ratio = len(ref)/expected
    matrix = np.array([[ratio, 0, x0*len(ref)-ratio*pad],
                       [0, ratio, y0*len(ref)-ratio*pad]], dtype=np.float64)
    warped = cv2.warpAffine(ref, matrix, (size+2*pad, size+2*pad),
                            flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_REPLICATE)
    warped = detail(warped, 5)
    centers, offsets, scores = [], [], []
    steps = np.rint(np.linspace(.10, .74, 5)*size).astype(int)
    for y in steps:
        for x in steps:
            part = query[y:y+tile, x:x+tile]
            if part.std() < .9:
                continue
            search = warped[y:y+tile+2*pad, x:x+tile+2*pad]
            score, dx, dy = best_offset(search, part)
            if score >= .22:
                centers.append((x+tile/2, y+tile/2))
                offsets.append((dx-pad, dy-pad))
                scores.append(score)
    if len(centers) < 7:
        return None
    centers = np.asarray(centers, np.float32)
    offsets = np.asarray(offsets, np.float32)
    transform, mask = cv2.estimateAffinePartial2D(
        centers, centers+offsets, ransacReprojThreshold=2, maxIters=250)
    if transform is None:
        return None
    good = mask.ravel().astype(bool)
    if (good.sum() < 7 or min(np.ptp(centers[good], axis=0)) < size*.27
            or abs(transform[0, 1]) > .008 or abs(transform[0, 0]-1) > .035):
        return None
    mean = float(np.mean(np.asarray(scores)[good]))
    if mean < .30:
        return None
    # North-up only. Fit one scale and separate translations, without rotation.
    points = centers[good]
    delta = offsets[good]
    centered = points-points.mean(axis=0)
    drift = float(np.sum(centered*delta)/np.sum(centered**2))
    dx, dy = np.median(delta-drift*points, axis=0)
    return Alignment(name, x0+float(dx)/expected, y0+float(dy)/expected,
                     (1+drift)*size/(original*expected), mean*int(good.sum()))


def register(image, factor, references, metadata):
    """Search with the current cell scale, then reject weak or ambiguous matches."""
    gray = clean_map(image)
    size, margin, pad = 110, 13, 36
    small = cv2.resize(gray, (size, size), interpolation=cv2.INTER_AREA)
    query = detail(small, 3)[margin:-margin, margin:-margin].copy()
    extent = len(gray)*factor
    candidates = []
    for name, ref in references.items():
        x0, y0, x1, y1 = metadata[name]["bounds"]
        ratio = (x1-x0)/extent
        if not .6 <= ratio <= 5 or abs((y1-y0)/(x1-x0)-1) > .01:
            continue
        pixels = round(size*ratio)
        coarse = cv2.resize(ref, (pixels, pixels), interpolation=cv2.INTER_AREA)
        padded = cv2.copyMakeBorder(detail(coarse, 3), pad, pad, pad, pad, cv2.BORDER_CONSTANT)
        score, x, y = best_offset(padded, query)
        if score > .16:
            candidates.append((score, name, ratio, (x-pad-margin)/pixels, (y-pad-margin)/pixels))
    if not candidates:
        return None
    side = min(len(gray), 420)
    fine = detail(cv2.resize(gray, (side, side), interpolation=cv2.INTER_AREA), 5)
    matches = []
    for score, name, ratio, x, y in sorted(candidates, reverse=True)[:5]:
        found = refine(name, fine, references[name], side*ratio, x, y, len(gray))
        if found is not None:
            matches.append(found)
    matches.sort(key=lambda m: m.quality, reverse=True)
    if not matches:
        return None
    if len(matches) > 1 and matches[1].quality >= matches[0].quality*.85:
        # Summer/winter and event variants can share most roads. Compare
        # the actual aligned textures, weighting the areas where they differ.
        pair = matches[:2]
        if len(matches) > 2 and matches[2].quality >= matches[0].quality*.85:
            return None
        regions = []
        for m in pair:
            ref = references[m.name]
            scale = m.per_pixel*len(gray)/side
            matrix = np.array([[scale, 0, m.left], [0, scale, m.top]])*len(ref)
            aligned = cv2.warpAffine(ref, matrix, (side, side),
                                     flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR,
                                     borderMode=cv2.BORDER_REPLICATE)
            regions.append(detail(aligned, 5))
        weight = np.abs(regions[0]-regions[1])
        weight[:side//10] = weight[-side//10:] = 0
        weight[:, :side//10] = weight[:, -side//10:] = 0
        if np.count_nonzero(weight > 2) < side*side*.015:
            return None
        q = fine*weight
        scores = [np.sum(q*r)/max(1e-6, np.sqrt(np.sum(q*fine)*np.sum(weight*r*r)))
                  for r in regions]
        if max(scores) < .45 or abs(scores[0]-scores[1]) < .08:
            return None
        return pair[int(np.argmax(scores))]
    return matches[0]


class Terrain:
    """One local reference collection and one active elevation grid per worker."""
    def __init__(self, game=None):
        self.game = game or game_folder()
        self.files = levels(self.game)
        self.refs = {}
        self.current = None
        self.grid = None
        if not self.files:
            return
        self.decoder = Decoder()
        self.metadata = json.loads((ROOT / "distance/vendor/bounds.json").read_text())
        pack = MapPack(self.game / "content/base/res/locations_maps.dxp.bin")
        for name, file in self.files.items():
            try:
                if name in self.metadata and list(height_info(file)) == self.metadata[name]["grid"]:
                    self.refs[name] = pack.reference(name, self.decoder)
            except Exception:
                logging.exception("Cannot load minimap %s", name)

    def lookup(self, image, factor, reading):
        if not self.refs or reading.player.edge:
            return None
        match = register(image, factor, self.refs, self.metadata)
        if match is None:
            return None
        meta = self.metadata[match.name]
        player = match.world(reading.player, meta["bounds"])
        marker = match.world(reading.marker, meta["bounds"])
        if self.current != match.name:
            file = self.files[match.name]
            if list(height_info(file)) != meta["grid"]:
                raise ValueError("Карта изменилась. Перезапустите программу.")
            self.grid, _ = read_heights(file, self.decoder)
            self.current = match.name
        a = elevation(self.grid, meta["grid"], player)
        b = elevation(self.grid, meta["grid"], marker)
        return Relief(match.name, a, b, reading.distance)
