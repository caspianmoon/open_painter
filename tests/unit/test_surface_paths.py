"""World spacing, repeats, tapered widths and bounded rejection."""

import unittest

import numpy as np

from open_painter.painting import surface_path


def plane(p):
    return (p[0], p[1], 0.0), (0.0, 0.0, 1.0), 5, abs(p[2])


class Paths(unittest.TestCase):
    def test_path_round_trip_and_corrupt_data(self):
        points = [[0, 0, 0], [1, 1, 0, 0.4]]
        data = surface_path.data(points, {"curve": "LINEAR", "phase": 0.58})
        restored = surface_path.decode(data)
        self.assertEqual(restored["points"], points)
        self.assertEqual(surface_path.data(points, restored), data)
        for invalid in (
            "[]",
            "{",
            '{"points":[[0,0,0],[1,0,NaN]]}',
            '{"points":[[0,0,0],[1,0,1]],"closed":"yes"}',
        ):
            with self.assertRaises(ValueError):
                surface_path.decode(invalid)

    def test_tiled_brush_matches_single_batch_including_flow_and_alpha(self):
        from unittest.mock import patch

        from open_painter.painting import stroke_raster

        rng = np.random.default_rng(438)
        positions = rng.uniform([0, -0.025, 0], [1, 0.025, 0], (830, 3)).astype(np.float32)
        normals = np.broadcast_to(np.float32([0, 0, 1]), positions.shape)
        samples = self.build([[0, 0, 0], [1, 0, 0]])[0]
        alpha = rng.random((16, 16), dtype=np.float32)

        def allowed(texels, a, b):
            return (texels[:, None] + np.arange(a, b)) % 3 != 0

        for mode in ("FLOW", "MAX"):

            def paint(limit):
                with (
                    patch("open_painter.native_bridge.paint.cpu_library", return_value=None),
                    patch.object(stroke_raster, "PAIR_TILE", limit),
                ):
                    return stroke_raster.kernel(
                        positions,
                        normals,
                        samples,
                        flow=0.35,
                        accumulate=mode,
                        eligible=allowed,
                        alpha_texture=alpha,
                    )

            expected = paint(1_000_000)
            self.assertGreater(expected.max(), 0.2)
            np.testing.assert_array_equal(expected, paint(5113))

    def build(self, points, **settings):
        return surface_path.build(points, 0.01, plane, **settings)

    def test_spacing_ignores_segments(self):
        simple = [[0, 0, 0], [1.0, 0, 0]]
        split = [simple[0], [0.077, 0, 0], [0.82, 0, 0], simple[1]]
        for pattern in ("LINE", "DASHES", "DOTS"):
            options = dict(pattern=pattern, pitch=10, phase=0.24, curve="LINEAR")
            a, anchors, length = self.build(simple, **options)
            b = self.build(split, **options)[0]
            np.testing.assert_allclose(a, b, atol=1e-6)
            np.testing.assert_array_equal(a[:, :3], anchors[:, :3])
            np.testing.assert_array_equal(anchors[:, 3], 5)
            self.assertAlmostEqual(length, 1.0)
            if pattern == "DOTS":
                np.testing.assert_allclose(a[:, 0], np.arange(0.024, 1.0, 0.1), atol=1e-6)

    def test_pair_and_taper(self):
        a, _, _ = self.build(
            [[0, 0, 0, 1], [1, 0, 0, 2]], separation=6, offset=2, taper_start=0.2, taper_end=0.2
        )
        b, c = np.split(a, 2)
        np.testing.assert_allclose(b[:, 1], -0.01)
        np.testing.assert_allclose(c[:, 1], 0.05)
        np.testing.assert_allclose(b[:, 10], 1.0)
        self.assertLess(c[0, 7], 0.0001)
        self.assertLess(c[-1, 7], 0.0001)
        self.assertAlmostEqual(c[len(c) // 2, 7], 0.015, places=4)

    def test_loop_never_doubles_first_stamp(self):
        pts = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]
        rows, _, length = self.build(pts, closed=True, curve="LINEAR", pattern="DOTS", pitch=20)
        self.assertAlmostEqual(length, 4.0)
        self.assertEqual(len(rows), 20)
        np.testing.assert_allclose(
            np.linalg.norm(np.roll(rows[:, :3], 1, axis=0) - rows[:, :3], axis=1), 0.2, atol=1e-6
        )
        q = self.build(pts + [pts[0]], closed=True, curve="LINEAR", pattern="DOTS", pitch=20)[0]
        np.testing.assert_array_equal(q, rows)

    def test_fit_and_limits(self):
        rows, _, _ = self.build([[0, 0, 0], [0.3, 0.3, 0], [0.6, 0, 0]])
        keep = surface_path.simplify(rows, 0.01)
        self.assertTrue(2 < len(keep) < len(rows) / 2)
        for points in (
            [[0, 0, 0], [0, 0, 0]],
            [[0, 0, 0], [1, 0, 2]],
            [[0, 0, 0], [1, 0, 0, -1]],
            [[0, 0, 0], [1e6, 0, 0]],
            [[0, 0, 0], [1, 0, np.nan]],
        ):
            with self.assertRaises(ValueError):
                self.build(points)
