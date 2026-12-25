"""A baked occlusion map loses the grain of its few rays and keeps its creases and islands."""

import importlib
import sys
import types
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2] / "src" / "open_painter"
if "open_painter" not in sys.modules:
    package = types.ModuleType("open_painter")
    package.__path__ = [str(ROOT)]
    sys.modules["open_painter"] = package

occlusion = importlib.import_module("open_painter.baking.occlusion")

SIDE = 256


def baked(truth, rays, seed=3):
    """What a bake of ``rays`` rays makes of the true occlusion."""
    return (np.random.default_rng(seed).binomial(rays, truth) / rays).astype(np.float32)


def error(values, truth, where):
    return float(np.sqrt(((values - truth)[where] ** 2).mean()))


class Clean(unittest.TestCase):
    def setUp(self):
        self.x = np.tile(np.linspace(0, 1, SIDE, dtype=np.float32), (SIDE, 1))
        self.whole = np.zeros((SIDE, SIDE), np.int32)

    def test_grain_goes_and_the_shading_stays(self):
        truth = 0.55 + 0.4 * np.sin(self.x * 3) ** 2
        for rays, share in ((16, 0.25), (32, 0.25), (128, 0.35)):
            noisy = baked(truth, rays)
            out = occlusion.clean(noisy, self.whole, rays)
            inner = np.s_[8:-8, 8:-8]
            self.assertLess(error(out, truth, inner), share * error(noisy, truth, inner), rays)
            self.assertLess(abs(float((out - noisy).mean())), 0.004, rays)  # no lighter, no darker

    def test_a_crease_is_not_washed_out(self):
        truth = np.where(self.x < 0.5, 0.95, 0.25).astype(np.float32)
        out = occlusion.clean(baked(truth, 32), self.whole, 32)
        edge = SIDE // 2
        for column, value in ((edge - 1, 0.95), (edge, 0.25)):
            self.assertLess(abs(float(out[:, column].mean()) - value), 0.03)

    def test_islands_never_mix(self):
        """Neighbours in the image that are strangers on the model keep their own values."""
        island = np.where(self.x < 0.5, 0, 1).astype(np.int32)
        truth = np.where(island == 0, 0.90, 0.82).astype(np.float32)  # closer than 16 rays can tell
        noisy = baked(truth, 16)
        out = occlusion.clean(noisy, island, 16)
        alone = occlusion.clean(np.where(island == 0, noisy, 0), np.where(island == 0, 0, -1), 16)
        np.testing.assert_array_equal(out[island == 0], alone[island == 0])
        self.assertGreater(float(out[:, SIDE // 2 - 1].mean() - out[:, SIDE // 2].mean()), 0.06)

    def test_what_is_certain_stays(self):
        """Open sky, a sealed corner and the texels outside the islands come back as they were."""
        for value in (0.0, 1.0):
            flat = np.full((SIDE, SIDE), value, np.float32)
            np.testing.assert_allclose(occlusion.clean(flat, self.whole, 16), flat, atol=1e-6)
        island = np.where(self.x < 0.5, 0, -1).astype(np.int32)
        noisy = baked(np.full_like(self.x, 0.7), 16)
        np.testing.assert_array_equal(
            occlusion.clean(noisy, island, 16)[island < 0], noisy[island < 0]
        )
        empty = np.full((SIDE, SIDE), -1, np.int32)
        np.testing.assert_array_equal(occlusion.clean(noisy, empty, 16), noisy)

    def test_a_lone_hit_under_open_sky_is_grain(self):
        """One ray in sixteen on a nearly open surface used to survive as a dot."""
        noisy = baked(np.full_like(self.x, 0.996), 16)
        self.assertGreater(int((noisy < 0.95).sum()), 1000)
        self.assertGreater(float(occlusion.clean(noisy, self.whole, 16)[8:-8, 8:-8].min()), 0.95)

    def test_the_rows_of_a_band_do_not_show(self):
        noisy, rows = baked(0.55 + 0.4 * self.x, 16), occlusion.ROWS
        whole = occlusion.clean(noisy, self.whole, 16)
        try:
            occlusion.ROWS = 37
            np.testing.assert_array_equal(occlusion.clean(noisy, self.whole, 16), whole)
        finally:
            occlusion.ROWS = rows


if __name__ == "__main__":
    unittest.main()
