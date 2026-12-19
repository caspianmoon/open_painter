"""Regressions for weathering, local occlusion and normal stacking."""

import unittest

import numpy as np

from open_painter.aging import model
from open_painter.aging.environments import ENVIRONMENTS
from open_painter.export.relief_ao import visibility
from open_painter.generators.dirt import dirt
from open_painter.generators.edge_wear import edge_wear
from open_painter.texture_engine.filters import normal_combine
from open_painter.texture_engine.tiles import tile_normal


class ReliefTests(unittest.TestCase):
    def test_high_contrast_abrades_only_exposed_crests(self):
        edges = np.array([0, 0.3, 0.3, 1, 1])
        ao = np.array([1, 1, 1, 1, 0])
        noise = np.array([1, 1, 0, 1, 1])
        mask = edge_wear(edges, ao, noise, 0.9, 10, 0.8)
        np.testing.assert_equal(mask, [0, 1, 0, 1, 0])
        np.testing.assert_equal(dirt(ao, edges, noise, 1, 10, 1), [0, 0, 0, 0, 1])
        np.testing.assert_equal(dirt(ao, edges, noise, 0, 10, 1), 0)

    def test_tilted_surface_neutral_even_at_chart_border(self):
        y, x = np.mgrid[:24, :24].astype(np.float32)
        height = (x + y) / 64
        charts = np.where(x > 12, 1, 2)
        height[charts == 2] += 0.25
        np.testing.assert_allclose(visibility(height, 0.4, charts=charts), 1, atol=1e-6)

    def test_gutter_blocks_visibility_but_never_across_empty_texels(self):
        h = np.ones((21, 21), np.float32)
        h[:, 7:14] = 0
        self.assertLess(visibility(h, 0.4)[10, 10], 0.5)
        charts = np.ones_like(h)
        charts[:, [7, 13]] = 0
        np.testing.assert_allclose(visibility(h, 0.4, charts=charts), 1)
        np.testing.assert_equal(visibility(h, 0), 1)

    def test_repeat_invariance(self):
        h = np.random.default_rng(5).random((137, 137), dtype=np.float32)

        def roll(a):
            return np.roll(a, (10, 28), axis=(0, 1))

        ao = visibility(h, 0.05, repeat=True)
        np.testing.assert_array_equal(visibility(roll(h), 0.05, repeat=True), roll(ao))
        n = tile_normal(h, 0.02)
        np.testing.assert_array_equal(tile_normal(roll(h), 0.02), roll(n))
        np.testing.assert_allclose(np.linalg.norm(n * 2 - 1, axis=-1), 1, atol=3e-7)

    def test_filtering_does_not_change_normal_direction(self):
        base = np.array([0.8, 0.5, 0.9])
        detail = np.array([0.5, 0.2, 0.9])
        for mode in ("RNM", "WHITEOUT", "ADD", "REPLACE"):
            with self.subTest(mode=mode):
                actual = normal_combine(0.5 + 0.25 * (base - 0.5), 0.5 + 0.4 * (detail - 0.5), mode)
                np.testing.assert_allclose(actual, normal_combine(base, detail, mode), atol=5e-7)
        rgba = np.full((3, 2, 4), 0.4, np.float32)
        result = normal_combine(rgba, detail, "REPLACE")
        np.testing.assert_allclose(result[..., :3], np.broadcast_to(detail, (3, 2, 3)), atol=1e-7)
        np.testing.assert_array_equal(result[..., 3], rgba[..., 3])

    def test_unpremultiply_roundoff_is_not_a_normal(self):
        grey = np.full(3, np.nextafter(np.float32(0.5), np.float32(1)))
        detail = np.array([0.5, 0.2, 0.9])
        for mode in ("RNM", "WHITEOUT", "ADD"):
            with self.subTest(mode=mode):
                np.testing.assert_allclose(normal_combine(grey, detail, mode), detail, atol=1e-7)

    def test_cleaning_happens_on_the_specified_day(self):
        metal = model.Construction("CARBON_STEEL", ("OIL_PAINT",))
        period = model.Segment(0.07, ENVIRONMENTS["COASTAL"])
        state = model.simulate(metal, [period], [model.Event(0.03, "CLEAN")])
        expected = model.State()
        args = (expected, metal, period.exposure, period.usage, period.maintenance)
        model.step(*args, 0.03)
        model.apply_event(expected, metal, "CLEAN")
        model.step(*args, 0.04)
        for key, value in state.as_dict().items():
            self.assertAlmostEqual(value, expected.as_dict()[key], msg=key)

    def test_anniversary_includes_repaint_after_fractional_season(self):
        metal = model.Construction("CARBON_STEEL", ("OIL_PAINT",))
        samples = []
        model.simulate(
            metal,
            [model.Segment(0.29), model.Segment(1.77)],
            [model.Event(1, "REPAINT")],
            samples=samples,
        )
        self.assertEqual([year for year, _ in samples], [1.0, 2.0])
        self.assertEqual(samples[0][1]["coating_loss"], 0)
        self.assertGreater(samples[1][1]["coating_loss"], 0)
