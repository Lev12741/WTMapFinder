"""Static HUD artwork. Only the small timer bar changes between readings."""
from dataclasses import dataclass
from functools import lru_cache
from math import cos, radians, sin
from pathlib import Path
import os

from PIL import Image, ImageDraw, ImageFont
from .terrain import Relief

KEY = "#010101"
GOLD = "#ffcf5c"
MINT = "#65f0cf"
IVORY = "#f4f8fc"
MUTED = "#bdcbd8"
ORANGE = "#ff9675"
PANEL = "#0e1925"
TRACK = "#324456"
AA = 3


@dataclass(frozen=True)
class Display:
    distance: float
    bearing: float
    cell: float
    manual: bool = False
    edge: bool = False
    relief: Relief | None = None


@lru_cache(maxsize=24)
def font(size, bold=True):
    path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    try:
        return ImageFont.truetype(str(path / ("segoeuib.ttf" if bold else "seguisb.ttf")), size*AA)
    except OSError:
        return ImageFont.truetype(str(path / "arial.ttf"), size*AA)


def length(text, size, bold=True):
    return font(size, bold).getlength(text) / AA


class Panel:
    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.image = Image.new("RGB", (AA*width, AA*height), KEY)
        self.draw = ImageDraw.Draw(self.image)
        self.draw.rounded_rectangle((0, 0, AA*width-1, AA*height-1),
                                    radius=10*AA, fill=PANEL, outline="#526679", width=AA)

    def text(self, x, y, value, size, color, bold=True, anchor="ls", tracking=0):
        face = font(size, bold)
        if tracking:
            for char in value:
                self.draw.text((x*AA, y*AA), char, font=face, anchor=anchor, fill=color)
                x += face.getlength(char)/AA + tracking
        else:
            self.draw.text((x*AA, y*AA), value, font=face, anchor=anchor, fill=color)

    def line(self, points, color, width=1):
        self.draw.line([(round(x*AA), round(y*AA)) for x, y in points],
                       fill=color, width=round(width*AA), joint="curve")

    def ring(self, x, y, r, color, width=1):
        self.draw.ellipse(((x-r)*AA, (y-r)*AA, (x+r)*AA, (y+r)*AA),
                          outline=color, width=round(width*AA))

    def reticle(self, x, y, color):
        self.ring(x, y, 6, color, 1.4)
        self.ring(x, y, 1.3, color, 1.5)
        for sign in (-1, 1):
            self.line([(x+3.8*sign, y), (x+8.5*sign, y)], color, 1.3)
            self.line([(x, y+3.8*sign), (x, y+8.5*sign)], color, 1.3)

    def compass(self, x, y, bearing):
        def polar(degrees, radius):
            angle = radians(degrees)
            return x+sin(angle)*radius, y-cos(angle)*radius

        self.ring(x, y, 20, "#486071", 1.3)
        for angle in range(0, 360, 30):
            major = angle % 90 == 0
            self.line([polar(angle, 15.5 if major else 17.5), polar(angle, 20)],
                      IVORY if angle == 0 else "#8da2b5", 1.7 if major else 1)
        needle = [polar(bearing + da, r) for da, r in ((0, 13), (143, 11), (180, 5), (217, 11))]
        self.draw.polygon([(round(a*AA), round(b*AA)) for a, b in needle], fill=MINT)

    def finish(self, zoom):
        width, height = round(self.width*zoom), round(self.height*zoom)
        art = self.image.resize((width, height), Image.Resampling.LANCZOS)
        # Match the exact Tk color key outside the rounded outline.
        mask = Image.new("1", art.size)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, width-1, height-1), round(10*zoom), fill=1)
        return Image.composite(art, Image.new("RGB", art.size, KEY), mask)


def reading_panel(value, settings, zoom=1):
    dist, az = settings.show_distance, settings.show_bearing
    number = f"{value.distance:.0f}"
    degrees = f"{round(value.bearing, 1) % 360:.1f}°".replace(".", ",")
    subtitle = "Вручную" if value.manual else f"{value.cell:g}".replace(".", ",") + " м/кл."
    accent = GOLD if dist else MINT
    terrain = value.relief if dist and not value.edge else None
    heading = ("ПО ПРЯМОЙ" if terrain else "ПО КАРТЕ") if dist else "АЗИМУТ"
    digits = length(number, 43)
    split = max(148, round(57 + digits))
    width = split + 159 if dist and az else max(231, split)
    width = max(width, round(155 + length(subtitle, 13, False)))
    if terrain:
        delta = "Перепад " + terrain.delta_text
        flat = f"По карте {terrain.horizontal:.0f} м"
        width = max(width, round(49+length(delta, 14)+length(flat, 13, False)))
    panel = Panel(width, 92 + (24 if value.edge or terrain else 0))
    panel.reticle(23, 19, accent)
    panel.text(39, 23, heading, 11, IVORY, tracking=1.5)
    panel.text(width-16, 24, subtitle, 13, MUTED, False, "rs")
    if dist:
        panel.text(14, 69, number, 43, GOLD)
        panel.text(20 + digits, 69, "м", 22, GOLD, False)
    if dist and az:
        panel.line([(split, 35), (split, 73)], "#384d60")
        panel.compass(split+37, 54, value.bearing)
        panel.text(split+70, 47, "АЗИМУТ", 10, MUTED, tracking=1.2)
        panel.text(split+69, 70, degrees, 23, MINT)
    elif az:
        panel.compass(36, 54, value.bearing)
        panel.text(69, 69, degrees, 39, MINT)
    if value.edge:
        panel.text(16, 92, "Край карты  ·  замер неточный", 13, ORANGE, False)
    elif terrain:
        panel.text(16, 94, delta, 14, IVORY)
        panel.text(width-16, 94, flat, 13, MUTED, False, "rs")
    return panel.finish(zoom), accent


def message_panel(message, zoom=1):
    lines = []
    line = ""
    for word in message.split():
        trial = f"{line} {word}".strip()
        if line and length(trial, 16, False) > 356:
            lines.append(line)
            line = ""
        while length(word, 16, False) > 356:
            count = 1
            while length(word[:count+1], 16, False) <= 356:
                count += 1
            lines.append(word[:count])
            word = word[count:]
        line = f"{line} {word}".strip()
    lines.append(line)
    width = max(229, round(max(length(s, 16, False) for s in lines))+34)
    panel = Panel(width, 51 + 22*len(lines))
    panel.ring(23, 19, 7, ORANGE, 1.5)
    panel.text(23, 23, "!", 12, ORANGE, anchor="ms")
    panel.text(39, 23, "НЕТ ЗАМЕРА", 11, ORANGE, tracking=1.3)
    for i, line in enumerate(lines):
        panel.text(16, 47 + i*22, line, 16, IVORY, False)
    return panel.finish(zoom), ORANGE
