import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from rangefinder.app import Analyzer
from rangefinder.hud import Display, GOLD, MINT, ORANGE, message_panel, reading_panel
from rangefinder.core import (DATA, PROFILES, Detector, NotFound, Region, Target,
                              auto_region, best_pair, calibrate, combine, grid_spacing, measure,
                              player_arrows)
from rangefinder.scale import Scale, ScaleError, automatic
from rangefinder.settings import Settings, shortcut
from rangefinder.windows import Hotkeys


def example(i):
    with Image.open(DATA / f"images/Map{i}.png") as file:
        return file.convert("RGB")


class ScaleTests(unittest.TestCase):
    def test_profiles(self):
        expected = [(250, 41.5), (350, 46.67), (350, 54.5), (225, 57.17), (225, 60.83),
                    (400, 75), (400, 75), (225, 122.17), (250, 160)]
        for screen, (_, _, profile) in PROFILES.items():
            with self.subTest(screen=screen), Image.open(DATA / f"resolution_{profile}/Map.png") as im:
                scale = automatic(im, screen)
                metres, step = expected[profile]
                self.assertEqual(scale.metres, metres)
                self.assertAlmostEqual(scale.pixels, step, delta=.01)
                self.assertEqual(scale.source, "сетка + линейка")

    def test_full_screen(self):
        with Image.open(DATA / "images/screen3.png") as im:
            self.assertEqual(automatic(im.crop(auto_region(im.size).box), im.size).metres, 275)

    def test_unlisted_resolutions(self):
        image = example(15)
        for screen in ((1280, 720), (1600, 900), (2560, 1080), (2560, 1600),
                       (3200, 1800), (3840, 1600), (5120, 1440)):
            with self.subTest(screen=screen):
                region = auto_region(screen)
                self.assertEqual(region.box[2:], screen)
                self.assertEqual(region.side, round(screen[1] * .42))
                crop = image.resize((region.side, region.side))
                self.assertEqual(automatic(crop, screen).metres, 350)

    def test_no_stale_scale(self):
        analyzer = Analyzer()
        with Image.open(DATA / "resolution_5/Map.png") as im:
            self.assertEqual(analyzer.analyze(im)[0].metres, 400)
        im = example(15)
        self.assertEqual(analyzer.analyze(im)[0].metres, 350)
        ImageDraw.Draw(im).rectangle((345, 420, 406, 440), fill="white")
        with self.assertRaises(ScaleError):
            analyzer.analyze(im)
        self.assertIsNotNone(analyzer.analyze(im, manual=Scale(350, 56, "вручную"))[1])
        with self.assertRaises(ScaleError):
            analyzer.analyze(im)

    def test_missing_grid_and_bar(self):
        im = example(15)
        ImageDraw.Draw(im).rectangle((0, 0, 50, 456), fill="gray")
        with self.assertRaises(ValueError):
            grid_spacing(im)
        self.assertEqual(automatic(im).factor, 6.25)
        ImageDraw.Draw(im).rectangle((0, 415, 456, 456), fill="gray")
        with self.assertRaises(ScaleError):
            automatic(im)

    def test_conflict(self):
        with patch("rangefinder.scale.grid_spacing", return_value=39.0):
            with self.assertRaises(ScaleError):
                automatic(example(25))

    def test_empty(self):
        for color in ("black", "gray", "white"):
            with self.assertRaises(ScaleError):
                automatic(Image.new("RGB", (605, 605), color))

    def test_invalid_manual_scale(self):
        for args in [(25, 0), (0, 50), (-25, 50), (math.inf, 50), (25, math.nan)]:
            with self.assertRaises(ValueError):
                calibrate(*args)

    def test_resized_maps(self):
        im = example(15)
        for side in (329, 384, 420, 444, 480, 500, 605, 900, 1196):
            with self.subTest(side=side):
                scale = automatic(im.resize((side, side)))
                self.assertEqual(scale.metres, 350)
                self.assertAlmostEqual(scale.pixels, 56 * side / 456, delta=1.1)

    def test_synthetic_numbers(self):
        for font_name in ("tahoma", "arial", "segoeui", "trebuc", "calibri", "verdana"):
            font = ImageFont.truetype(font_name + ".ttf", 18)
            for metres in range(100, 626, 25):
                with self.subTest(font=font_name, metres=metres):
                    im = Image.new("L", (456, 456), 142)
                    draw = ImageDraw.Draw(im)
                    draw.rectangle((346, 441, 405, 443), fill=0)
                    draw.text((376, 439), f"{metres} m", font=font, fill=0, anchor="mb")
                    self.assertEqual(automatic(im).metres, metres)


class DetectionTests(unittest.TestCase):
    def test_real_model(self):
        detector = Detector()
        for i, x, y, mx, my, distance, bearing in (
                (15, 122, 212, 269.5, 279, 1014, 114.5),
                (25, 125.5, 211.5, 272.5, 261, 971, 108.6)):
            with self.subTest(i=i):
                im = example(i)
                p, m = detector.detect(im)
                self.assertLess(math.hypot(p.x-x, p.y-y), 2)
                self.assertLess(math.hypot(m.x-mx, m.y-my), 2)
                result = measure(p, m, automatic(im).factor)
                self.assertAlmostEqual(result.distance, distance, delta=4)
                self.assertAlmostEqual(result.bearing, bearing, delta=.5)

    def test_ambiguity(self):
        with self.assertRaises(NotFound):
            combine(Target(10, 10, .9), Target(20, 10, .9), 480)

    def test_scores(self):
        rows = np.array([[10, 10, 5, 5, .99, .3, .1, .1],
                         [30, 60, 5, 5, .88, .1, .99, .1],
                         [40, 20, 5, 5, .90, .1, .05, .98]])
        p, m = best_pair(rows, 960, [(60, 120)])
        self.assertEqual((p.x, p.y, p.edge, m.x, m.y), (60, 120, False, 80, 40))
        with self.assertRaises(NotFound):
            best_pair(rows[:2], 960, [(60, 120)])
        with self.assertRaises(NotFound):
            best_pair(rows[2:], 960, [(60, 120)])

    def test_blue_aircraft_and_gold_diamond_outrank_player(self):
        image = Image.new("RGB", (480, 480), "#302411")
        draw = ImageDraw.Draw(image)
        draw.polygon([(15, 468), (20, 455), (22, 461), (30, 462)], fill="#174eff")
        draw.polygon([(154, 373), (158, 377), (154, 381), (150, 377)], fill="#ffcc1e")
        # Both arrow classes can be predicted for the wrong icon.
        rows = np.array([[20, 462, 13, 13, .99, .01, .98, .01],
                         [154, 377, 8, 8, .97, .98, .01, .01],
                         [116, 434, 10, 10, .50, .90, .02, .08],
                         [199, 128, 22, 22, .90, .02, .01, .97]])
        for label in (0, 1):
            with self.subTest(label=label):
                rows[0, 5:7] = [.98, .01] if label == 0 else [.01, .98]
                with self.assertRaises(NotFound):
                    best_pair(rows, 480, player_arrows(np.asarray(image)))
        # A nearby blue ally must not mask the player's gold and white triangle.
        draw.rectangle((121, 432, 142, 440), fill="#174eff")
        draw.polygon([(111, 429), (120, 434), (111, 438), (113, 434)], fill="#fac938")
        draw.polygon([(114, 432), (118, 434), (114, 435)], fill="white")
        arrows = player_arrows(np.asarray(image))
        self.assertEqual(len(arrows), 1)
        p, m = best_pair(rows, 480, arrows)
        self.assertLess(math.hypot(p.x-116, p.y-434), 1)
        self.assertEqual((m.x, m.y), (199, 128))
        with self.assertRaises(NotFound):
            best_pair(rows, 480, arrows + [(20, 462)])

    def test_real_aircraft_and_overlap(self):
        detector = Detector()
        for profile, x, y in ((0, 27.5, 113), (1, 274.5, 225), (4, 301, 184.5),
                              (6, 185, 318), (7, 354.5, 786), (8, 1115.5, 420)):
            with self.subTest(profile=profile), Image.open(DATA / f"resolution_{profile}/Map.png") as im:
                p, _ = detector.detect(im)
                self.assertLess(math.hypot(p.x-x, p.y-y), 3)

    def test_bearings(self):
        origin = Target(10, 10, 1)
        for x, y, expected in [(10, 8, 0), (12, 10, 90), (10, 12, 180), (8, 10, 270)]:
            result = measure(origin, Target(x, y, 1), 6.25)
            self.assertEqual((result.distance, result.bearing), (12.5, expected))
        with self.assertRaises(ValueError):
            measure(origin, origin, 1)


class OverlayTests(unittest.TestCase):
    def test_existing_duration(self):
        self.assertEqual(Settings().duration, 11)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            for old, expected in ((7, 11), (8.5, 8.5)):
                path.write_text('{"left": 65, "duration": %s}' % old)
                loaded = Settings.load((1920, 1080), path)
                self.assertEqual((loaded.duration, loaded.left), (expected, 65))
            # A user can still explicitly choose seven seconds in this version.
            Settings(duration=7).save(path)
            self.assertEqual(Settings.load((1920, 1080), path).duration, 7)

    def test_display_modes(self):
        value = Display(1109, 15.2, 225)
        both, color = reading_panel(value, Settings())
        self.assertEqual(color, GOLD)
        only_distance, _ = reading_panel(value, Settings(show_bearing=False))
        only_azimuth, color = reading_panel(value, Settings(show_distance=False))
        self.assertEqual(color, MINT)
        self.assertLess(max(only_distance.width, only_azimuth.width), both.width)
        edge, _ = reading_panel(Display(10852, 359.99, 225, True, True), Settings())
        self.assertGreater(edge.height, both.height)
        error, color = message_panel("Нет замера. " * 12)
        self.assertEqual(color, ORANGE)
        self.assertLessEqual(error.width, 390)

    def test_compass(self):
        north, _ = reading_panel(Display(1109, 0, 225), Settings())
        east, _ = reading_panel(Display(1109, 90, 225), Settings())
        self.assertFalse(np.array_equal(np.asarray(north)[35:73, 173:211],
                                       np.asarray(east)[35:73, 173:211]))


class ConfigurationTests(unittest.TestCase):
    def test_screen(self):
        self.assertEqual(auto_region((3440, 1440)).box, (2835, 835, 3440, 1440))
        for size in list(PROFILES) + [(5120, 2280), (2560, 1080), (1280, 720)]:
            auto_region(size).validate(size)

    def test_save_reload(self):
        config = Settings(region=Region(500, 252, 440), duration=2.5, distance_mouse="x1")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "тест.json"
            config.save(path)
            self.assertEqual(config, Settings.load((1920, 1080), path))

    def test_validation(self):
        for settings in (Settings(region=Region(1900, 100, 440)), Settings(delay=-5),
                         Settings(distance="n"), Settings(show_distance=False, show_bearing=False),
                         Settings(duration=math.nan), Settings(scale="ctrl+wrong")):
            with self.assertRaises(ValueError):
                settings.validate((1920, 1080))
        self.assertEqual(shortcut("<ctrl>+n"), shortcut("Ctrl+N"))

    def test_hold_once(self):
        keyboard = Hotkeys(Settings())
        down = set()
        with patch("rangefinder.windows.user.GetAsyncKeyState",
                   side_effect=lambda k: 0x8000 if k in down else 0):
            down.add(ord("T"))
            self.assertEqual(keyboard.poll(), ["distance"])
            self.assertEqual(keyboard.poll(), [])
            down.clear()
            self.assertEqual(keyboard.poll(), [])
            down.update(shortcut("Ctrl+N"))
            self.assertEqual(keyboard.poll(), ["scale"])
