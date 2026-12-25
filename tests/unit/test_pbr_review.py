"""The physically based review: its limits, its sentences and the layers a finding lies under."""

import importlib.util
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def load():
    # The module is pure NumPy: loaded by path, without the add-on package (which needs bpy).
    spec = importlib.util.spec_from_file_location(
        "pbr_review_under_test", ROOT / "src/open_painter/analysis/pbr_review.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pbr = load()


def grey(*levels):
    """Linear RGB rows of the sRGB grey levels given, one texel each."""
    return np.array([[pbr.linear(level)] * 3 for level in levels], np.float32)


def scalar(*values):
    return np.array(values, np.float32).reshape(-1, 1)


class BaseColor(unittest.TestCase):
    def test_the_black_of_paint_is_the_limit_and_one_step_below_it_is_a_finding(self):
        self.assertEqual(pbr.review({"BASE_COLOR": grey(30, 30, 200)}), [])
        ((sentence, texels),) = pbr.findings({"BASE_COLOR": grey(29, 30, 200, 29)})
        self.assertIn("darker than sRGB 30 (#1e1e1e) on 50% of the surface", sentence)
        self.assertEqual(texels.tolist(), [True, False, False, True])

    def test_white_above_240_is_a_finding(self):
        self.assertEqual(pbr.review({"BASE_COLOR": grey(240, 100)}), [])
        ((sentence, texels),) = pbr.findings({"BASE_COLOR": grey(241, 100)})
        self.assertIn("brighter than sRGB 240 on 50% of the surface", sentence)
        self.assertEqual(texels.tolist(), [True, False])

    def test_a_small_accent_is_not_reported(self):
        # One texel in a hundred: under the 2% a finding starts at.
        self.assertEqual(pbr.review({"BASE_COLOR": grey(*([120] * 99), 5)}), [])
        self.assertEqual(len(pbr.review({"BASE_COLOR": grey(*([120] * 98), 5, 5)})), 1)

    def test_dark_metal_is_judged_as_metal_and_the_share_is_of_the_rest(self):
        found = pbr.findings(
            {
                "BASE_COLOR": grey(10, 10, 120, 120, 200, 200),
                "METALLIC": scalar(0, 0, 0, 0, 1, 1),
            }
        )
        ((sentence, texels),) = found
        self.assertIn("darker than sRGB 30 (#1e1e1e) on 50% of the non-metal surface", sentence)
        self.assertEqual(texels.tolist(), [True, True, False, False, False, False])

    def test_bare_metal_reflects_180_or_more(self):
        fine = {"BASE_COLOR": grey(180, 180, 120), "METALLIC": scalar(1, 1, 0)}
        self.assertEqual(pbr.review(fine), [])
        dim = {"BASE_COLOR": grey(179, 100, 250, 120), "METALLIC": scalar(1, 1, 1, 0)}
        ((sentence, texels),) = pbr.findings(dim)
        self.assertIn("darker than sRGB 180 on 67% of the bare metal (median sRGB 179)", sentence)
        # What to do about it names the finish that is authored this way most often.
        self.assertIn("whose metallic is 0", sentence)
        self.assertIn("Gun bluing and black oxide", sentence)
        self.assertEqual(texels.tolist(), [True, True, False, False])
        # Under half of the bare metal dim is a dark accent on it, not a dim metal.
        accent = {"BASE_COLOR": grey(100, 250, 250), "METALLIC": scalar(1, 1, 1)}
        self.assertEqual(pbr.review(accent), [])

    def test_a_film_the_metal_shows_through_is_not_dim_metal(self):
        # Tarnish with a metallic of 0.8, half and fully covering: dark, and rightly so.
        film = {"BASE_COLOR": grey(150, 100, 100), "METALLIC": scalar(0.9, 0.8, 0.95)}
        self.assertEqual(pbr.review(film), [])
        # The same colors on metal with nothing on it are a wrong base color.
        bare = {"BASE_COLOR": grey(150, 100, 100), "METALLIC": scalar(1, 0.96, 1)}
        ((sentence, texels),) = pbr.findings(bare)
        self.assertIn("0.8 for a film the metal shows through", sentence)
        self.assertTrue(texels.all())

    def test_a_trace_of_metal_is_not_judged(self):
        # One bare texel in a hundred is under the 2% of the surface the metal check starts at.
        found = {"BASE_COLOR": grey(*([120] * 99), 100), "METALLIC": scalar(*([0] * 99), 1)}
        self.assertEqual(pbr.review(found), [])


class Metallic(unittest.TestCase):
    def measured(self, *values):
        return {"METALLIC": scalar(*values)}

    def test_a_quarter_of_the_surface_in_the_middle_is_a_finding(self):
        under = self.measured(*([0.5] * 24), *([1.0] * 38), *([0.0] * 38))
        self.assertEqual(pbr.review(under), [])
        ((sentence, texels),) = pbr.findings(
            self.measured(*([0.5] * 25), *([1.0] * 37), *([0.0] * 38))
        )
        self.assertIn("between 0.3 and 0.7 on 25% of the surface", sentence)
        self.assertEqual(int(texels.sum()), 25)
        self.assertTrue(texels[:25].all())

    def test_the_band_includes_its_ends_and_nothing_outside_them(self):
        ((_, texels),) = pbr.findings(self.measured(0.3, 0.7, 0.29, 0.71, 0.3, 0.7, 0.0, 1.0))
        self.assertEqual(texels.tolist(), [True, True, False, False, True, True, False, False])

    def test_metal_under_a_thin_film_is_not_a_finding(self):
        # Grime at a third of full opacity over steel: 0.71 to 0.9 on the whole surface.
        self.assertEqual(pbr.review(self.measured(*np.linspace(0.71, 0.9, 50))), [])
        # A dusting of metal flake on paint, at the other end.
        self.assertEqual(pbr.review(self.measured(*np.linspace(0.1, 0.29, 50))), [])


class Roughness(unittest.TestCase):
    def test_one_flat_gloss_is_a_finding_of_the_whole_surface(self):
        ((sentence, texels),) = pbr.findings({"ROUGHNESS": scalar(*np.linspace(0.40, 0.47, 100))})
        self.assertIn("Roughness spans only 0.40 to 0.47", sentence)
        self.assertIsNone(texels)
        self.assertEqual(pbr.review({"ROUGHNESS": scalar(*np.linspace(0.30, 0.50, 100))}), [])


class Where(unittest.TestCase):
    def setUp(self):
        self.texels = np.array([True] * 10 + [False] * 10)

    def cover(self, *indices, size=20):
        mask = np.zeros(size, np.float32)
        mask[list(indices)] = 1
        return mask

    def test_names_the_layers_that_hold_it_largest_first(self):
        covers = [
            ("Paint", self.cover(0, 1)),
            ("Steel", self.cover(2, 3, 4, 5, 6, 7, 8, 9, 15)),
            ("Trim", self.cover(12, 13)),
        ]
        self.assertEqual(
            pbr.where(self.texels, covers), " It lies under Steel (80%) and Paint (20%)."
        )

    def test_one_holder_reads_as_one(self):
        self.assertEqual(
            pbr.where(self.texels, [("Steel", self.cover(*range(10)))]),
            " It lies under Steel (100%).",
        )

    def test_a_layer_holding_little_of_it_is_not_named(self):
        # One texel in ten is under the 15% a layer is named from; two are over it.
        self.assertEqual(pbr.where(self.texels, [("Trim", self.cover(0))]), "")
        self.assertEqual(
            pbr.where(self.texels, [("Trim", self.cover(0, 1))]), " It lies under Trim (20%)."
        )

    def test_a_layer_over_the_whole_surface_says_nothing(self):
        covers = [("Dust", np.ones(20, np.float32)), ("Steel", self.cover(*range(10)))]
        self.assertEqual(pbr.where(self.texels, covers), " It lies under Steel (100%).")
        self.assertEqual(pbr.where(self.texels, covers[:1]), "")

    def test_a_soft_mask_covers_from_half(self):
        soft = np.full(20, 0.49, np.float32)
        soft[:5] = 0.5
        self.assertEqual(pbr.where(self.texels, [("Film", soft)]), " It lies under Film (50%).")

    def test_three_at_most_and_the_stack_order_among_equals(self):
        covers = [
            (name, self.cover(*range(start, start + 2)))
            for name, start in (("A", 0), ("B", 2), ("C", 4), ("D", 6), ("E", 8))
        ]
        self.assertEqual(
            pbr.where(self.texels, covers), " It lies under A (20%), B (20%) and C (20%)."
        )

    def test_nothing_to_locate(self):
        covers = [("Steel", self.cover(*range(10)))]
        self.assertEqual(pbr.where(None, covers), "")
        self.assertEqual(pbr.where(np.zeros(20, bool), covers), "")


if __name__ == "__main__":
    unittest.main()
