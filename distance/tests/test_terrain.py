import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from rangefinder.app import Analyzer
from rangefinder.core import DATA, Target
from rangefinder.terrain import Alignment, Relief, Terrain, elevation, register
from rangefinder.terrain_data import read_heights


class TerrainTests(unittest.TestCase):
    def test_signed_difference(self):
        for start, end, label in [(5, 8, "+3 м"), (8, 5, "-3 м")]:
            relief = Relief("example", start, end, 4)
            self.assertEqual(relief.delta_text, label)
            self.assertEqual(relief.distance, 5)
        self.assertEqual(Relief("example", 1, .9, 4).delta_text, "0 м")

    def test_alignment_and_north_up_sampling(self):
        match = Alignment("example", .1, .2, .01, 10)
        bounds = (-10, -10, 10, 10)
        point = match.world(Target(15, 5, 1), bounds)
        self.assertEqual(point, (-5, 5))
        grid = np.array([[10, 20, 30], [40, 50, 60], [70, 80, 90]])
        info = (10, 3, 3, -10, -10)
        self.assertEqual(elevation(grid, info, point), 30)
        self.assertEqual(elevation(grid, info, (-5, -5)), 60)
        with self.assertRaises(ValueError):
            match.world(Target(110, 0, 1), bounds)
        with self.assertRaises(ValueError):
            elevation(grid, info, (-11, 0))

    def test_ambiguous_match(self):
        ref = np.random.default_rng(42).integers(50, 200, (768, 768), dtype=np.uint8)
        image = Image.fromarray(ref[100:676, 80:656]).resize((456, 456))
        meta = {key: {"bounds": (0, 0, 768, 768)} for key in ("summer", "winter")}
        self.assertIsNotNone(register(image, 576/456, {"summer": ref}, meta))
        self.assertIsNone(register(image, 576/456, {key: ref for key in meta}, meta))

    def test_fallback(self):
        analyzer = Analyzer()
        with Image.open(DATA / "images/Map15.png") as file:
            image = file.convert("RGB")
        with patch("rangefinder.app.Terrain") as ctor:
            _, flat, error, relief, _ = analyzer.analyze(image, use_heights=False)
            ctor.assert_not_called()
            self.assertFalse(error)
            self.assertIsNone(relief)
            self.assertEqual(round(flat.distance), 1014)
        with tempfile.TemporaryDirectory() as folder:
            analyzer.terrain = Terrain(Path(folder))
            _, reading, error, relief, note = analyzer.analyze(image)
            self.assertEqual(reading.distance, flat.distance)
            self.assertFalse(error)
            self.assertIsNone(relief)
            self.assertEqual(note, "Нет файлов рельефа")
        with patch.object(analyzer.terrain, "lookup", side_effect=ValueError("Сбой чтения")):
            _, reading, error, relief, note = analyzer.analyze(image)
            self.assertEqual(reading.distance, flat.distance)
            self.assertFalse(error)
            self.assertIsNone(relief)
            self.assertEqual(note, "Сбой чтения")


@unittest.skipUnless(os.getenv("WT_TEST_LEVELS") == "1", "Requires installed ground levels")
class LocalMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.terrain = Terrain()

    def test_examples(self):
        analyzer = Analyzer()
        analyzer.terrain = self.terrain
        for path, name, delta in [("images/Map15.png", "avg_poland", 0),
                                  ("resolution_6/Map.png", "avg_northern_india", 93)]:
            with self.subTest(path=path), Image.open(DATA / path) as image:
                _, reading, error, relief, note = analyzer.analyze(image.convert("RGB"))
                self.assertFalse(error)
                self.assertIsNotNone(relief, note)
                self.assertEqual(relief.name, name)
                self.assertAlmostEqual(relief.difference, delta, delta=2)
                self.assertEqual(relief.horizontal, reading.distance)

    def test_installed_maps(self):
        t = self.terrain
        self.assertTrue(t.refs)
        self.assertEqual(set(t.refs), set(t.metadata).intersection(t.files))
        for name, ref in t.refs.items():
            with self.subTest(name=name):
                info = t.metadata[name]
                x0, _, x1, _ = info["bounds"]
                crop = Image.fromarray(ref[100:676, 80:656]).resize((456, 456))
                match = register(crop, (x1-x0)*576/768/456, t.refs, t.metadata)
                self.assertIsNotNone(match)
                self.assertEqual(match.name, name)
                self.assertAlmostEqual(match.left, 80/768, delta=.004)
                self.assertAlmostEqual(match.top, 100/768, delta=.004)
                grid, step = read_heights(t.files[name], t.decoder)
                self.assertEqual([step, *grid.shape[::-1]], info["grid"][:3])
                del grid
