"""Scratches and worn edges that look like use: what the patterns and the wear formula promise."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
# The package's own import pulls in Blender; the formula is plain NumPy.
import importlib.util

from open_painter.texture_engine import procedurals

PATH = Path(__file__).resolve().parents[2] / "src/open_painter/generators/edge_wear.py"
SPEC = importlib.util.spec_from_file_location("open_painter_edge_wear", PATH)
wear = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wear)


def joined(marks):
    """One number for each separate piece of a black and white picture; touching corners join."""
    label = np.where(marks, np.arange(marks.size).reshape(marks.shape) + 1, 0)
    while True:
        around, found = np.pad(label, 1), label
        for down in range(3):
            for across in range(3):
                shifted = around[down : down + marks.shape[0], across : across + marks.shape[1]]
                found = np.where(marks, np.maximum(found, shifted), 0)
        if (found == label).all():
            return label
        label = found


def pieces(marks):
    """How many separate pieces a black and white picture has."""
    return len(np.unique(joined(marks))) - 1


def longest(marks):
    """How far the longest piece reaches, in texels."""
    down, across = np.nonzero(marks)
    piece = np.unique(joined(marks)[down, across], return_inverse=True)[1]
    reach = []
    for values in (down, across):
        low, high = np.full(piece.max() + 1, marks.size), np.zeros(piece.max() + 1, int)
        np.minimum.at(low, piece, values)
        np.maximum.at(high, piece, values)
        reach.append(high - low + 1)
    return np.hypot(*reach).max()


def square(side, cells):
    steps = (np.arange(side, dtype=np.float32) + 0.5) / side
    u, v = np.meshgrid(steps, steps)
    return u, v, dict(scale=cells)


class ScratchTests(unittest.TestCase):
    KINDS = ("FINE_SCRATCHES", "DRAG_SCRATCHES")

    def test_bounded_deterministic_and_strip_independent(self):
        u, v, size = square(96, 5)
        for kind in self.KINDS:
            for seed in (1, 2**31 + 7, -5):
                with self.subTest(kind=kind, seed=seed):
                    full = procedurals.evaluate(kind, u - 0.4, v + 3.1, seed=seed, **size)
                    strips = [
                        procedurals.evaluate(kind, u[a:b] - 0.4, v[a:b] + 3.1, seed=seed, **size)
                        for a, b in ((0, 1), (1, 40), (40, 96))
                    ]
                    np.testing.assert_array_equal(full, np.concatenate(strips))
                    self.assertEqual(full.dtype, np.float32)
                    self.assertTrue(np.isfinite(full).all())
                    self.assertTrue(0 <= full.min() and full.max() <= 1)

    def test_most_are_faint_and_few_are_deep(self):
        """Sticks of one strength are what made the old pattern look drawn."""
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                drawn = np.concatenate(
                    [
                        procedurals.evaluate(kind, *square(640, 6)[:2], scale=6, seed=seed).ravel()
                        for seed in (1, 2, 3)
                    ]
                )
                self.assertLess((drawn > 0.02).mean(), 0.35)  # mostly clean surface
                faint, deep = ((drawn > 0.02) & (drawn < 0.25)).mean(), (drawn > 0.6).mean()
                self.assertGreater(faint, 8 * deep)
                self.assertGreater(deep, 0)
                old = procedurals.evaluate("SCRATCHES", *square(640, 12)[:2], scale=12, seed=1)
                self.assertGreater((old > 0.6).mean(), 5 * deep)

    def test_drag_runs_one_way_and_fine_crosses(self):
        def turned(kind):
            drawn = procedurals.evaluate(kind, *square(768, 6)[:2], scale=6, seed=4)
            down, across = np.gradient(drawn)
            return np.abs(down).sum() / np.abs(across).sum()  # small when every line runs along v

        self.assertLess(turned("DRAG_SCRATCHES"), 0.22)
        self.assertGreater(turned("FINE_SCRATCHES"), 0.3)

    def test_what_digs_in_deep_soon_stops(self):
        """Long deep lines look drawn, and run from one part of a model on to the next."""
        for kind in self.KINDS:
            for seed in (1, 2):
                with self.subTest(kind=kind, seed=seed):
                    drawn = procedurals.evaluate(kind, *square(600, 9)[:2], scale=9, seed=seed)
                    self.assertLess(longest(drawn > 0.5) / (600 / 9), 1.7)
        drawn = procedurals.evaluate("DRAG_SCRATCHES", *square(600, 9)[:2], scale=9, seed=1)
        self.assertGreater(longest(drawn > 0.04) / (600 / 9), 3)

    def test_fine_ones_run_in_all_directions(self):
        """Most of them within a few degrees of each other look like combed hair."""

        def along(seed):
            down, across = np.gradient(
                procedurals.evaluate("FINE_SCRATCHES", *square(640, 6)[:2], scale=6, seed=seed)
            )
            # The line's direction lies across the slope; doubled, opposite ways are the same.
            turned = 2 * np.arctan2(down, across)
            return (
                np.abs((np.hypot(down, across) * np.exp(1j * turned)).sum())
                / np.hypot(down, across).sum()
            )

        self.assertLess(np.mean([along(seed) for seed in range(1, 7)]), 0.55)

    def test_a_scratch_is_much_longer_than_wide(self):
        drawn = procedurals.evaluate("DRAG_SCRATCHES", *square(1024, 6)[:2], scale=6, seed=8) > 0.25
        runs = []
        for rows in (drawn, drawn.T):
            ends = np.diff(np.pad(rows.astype(np.int8), ((0, 0), (1, 1))), axis=1).ravel()
            runs.append((np.flatnonzero(ends == -1) - np.flatnonzero(ends == 1)))
        across, along = np.median(runs[0]), np.percentile(runs[1], 90)
        self.assertGreater(along, 12 * across)

    def test_one_thinner_than_a_texel_is_a_faint_line(self):
        """Read at one point of each texel it falls apart into dots, which is no scratch at all.

        Averaged over each texel alone it still is a row of dashes: a texture is seen interpolated,
        so a line that moves slowly from one column of texels to the next has to show in both.
        """
        for kind in self.KINDS:
            for texels in (12, 24):
                with self.subTest(kind=kind, texels=texels):
                    side, parts = 240, 8
                    u, v = np.meshgrid(*[(np.arange(side, dtype=np.float32) + 0.5) / texels] * 2)
                    points = procedurals.evaluate(kind, u, v, seed=5, scale=1)
                    drawn = procedurals.evaluate(kind, u, v, seed=5, scale=1, texel=1 / texels)
                    u, v = np.meshgrid(
                        *[(np.arange(side * parts, dtype=np.float32) + 0.5) / (texels * parts)] * 2
                    )
                    covers = procedurals.evaluate(kind, u, v, seed=5, scale=1)
                    covers = covers.reshape(side, parts, side, parts).mean((1, 3))
                    seen = covers
                    for axis in (0, 1):
                        seen = (np.roll(seen, 1, axis) + 2 * seen + np.roll(seen, -1, axis)) / 4
                    self.assertAlmostEqual(float(drawn.mean() / covers.mean()), 1, delta=0.15)
                    like = [
                        np.corrcoef(values[2:-2, 2:-2].ravel(), seen[2:-2, 2:-2].ravel())[0, 1]
                        for values in (drawn, points)
                    ]
                    self.assertGreater(like[0], 0.9)
                    self.assertLess(like[1], 0.7)
                    broken, whole = (
                        pieces(values > 0.6 * np.quantile(values, 0.985))
                        for values in (drawn, seen)
                    )
                    self.assertLess(broken, 1.1 * whole)

    def test_each_texel_may_have_its_own_size(self):
        u, v, size = square(200, 9)
        wide = np.where(u < 0.5, np.float32(1 / 200), np.float32(1 / 60))
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                drawn = procedurals.evaluate(kind, u, v, seed=3, texel=wide, **size)
                for part, texel in ((u < 0.5, 1 / 200), (u >= 0.5, 1 / 60)):
                    alone = procedurals.evaluate(kind, u, v, seed=3, texel=texel, **size)
                    np.testing.assert_array_equal(drawn[part], alone[part])
                self.assertEqual(drawn.dtype, np.float32)

    def test_fine_texels_change_nothing(self):
        u, v, size = square(200, 4)
        for kind in self.KINDS:
            exact = procedurals.evaluate(kind, u, v, seed=3, **size)
            np.testing.assert_array_equal(
                exact, procedurals.evaluate(kind, u, v, seed=3, texel=1e-4, **size)
            )


class BreakupTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(5)
        self.places = rng.uniform(-90, 90, (3, 200_000)).astype(np.float32)

    def test_share_of_the_surface_matches_the_level(self):
        for field in (procedurals.wear_breakup, procedurals.wear_flakes):
            values = field(*self.places, 11)
            self.assertEqual(values.dtype, np.float32)
            for level in (0.1, 0.25, 0.5, 0.75, 0.9):
                self.assertAlmostEqual(float((values < level).mean()), level, delta=0.05)

    def test_rubbing_is_continuous_in_every_direction_and_seeded(self):
        values = procedurals.wear_breakup(*self.places, 11)
        for axis in range(3):
            moved = self.places.copy()
            moved[axis] += 0.01
            self.assertLess(np.abs(procedurals.wear_breakup(*moved, 11) - values).max(), 0.09)
        for field in (procedurals.wear_breakup, procedurals.wear_flakes):
            self.assertLess(
                np.corrcoef(field(*self.places, 11), field(*self.places, 12))[0, 1], 0.05
            )

    def test_flakes_are_torn_and_of_every_size(self):
        """Smooth noise makes round blobs of about one size; a coat breaks off in shards and specks."""
        x, y = np.meshgrid(*[np.arange(600, dtype=np.float32) / 20] * 2)  # twenty texels to a cell

        def runs(field):
            values = field(x, y, np.zeros_like(x), 5)
            ends = np.diff(np.pad((values > 0.7).astype(np.int8), ((0, 0), (1, 1))), axis=1).ravel()
            return (np.flatnonzero(ends == -1) - np.flatnonzero(ends == 1)) / 20, np.abs(
                np.diff(values, axis=1)
            )

        rubbed, flakes = runs(procedurals.wear_breakup), runs(procedurals.wear_flakes)
        self.assertGreater(len(flakes[0]), 2 * len(rubbed[0]))
        small, large = np.percentile(flakes[0], (25, 99))
        self.assertGreater(large, 12 * small)
        self.assertGreater(large, 1)  # some as large as the cell that names their size
        self.assertGreater(
            (flakes[1] > 0.1).mean(), 8 * (rubbed[1] > 0.1).mean()
        )  # a border is a step

    def test_shared_noise_changes_nothing(self):
        noise = procedurals.wear_noise(*self.places, 11)
        for field in (procedurals.wear_breakup, procedurals.wear_flakes):
            np.testing.assert_array_equal(field(*self.places, 11), field(*self.places, 11, noise))


class WornEdgeTests(unittest.TestCase):
    def setUp(self):
        # One long edge: distance from it across, places along it.
        self.away = np.linspace(0, 1.3, 90, dtype=np.float32)[:, None]
        turned = np.sin(np.pi / 4 * np.clip(1 - self.away, 0, 1))
        self.curvature = np.repeat(turned**3 * (turned * (turned * 6 - 15) + 10), 4000, axis=1)
        self.near = wear.nearness(self.curvature)
        self.fields = self.fields_of(4)

    def fields_of(self, cells):
        """What wear reads along the edge when the band is ``cells`` flakes deep."""
        along = np.broadcast_to(np.linspace(0, 400, 4000, dtype=np.float32), self.near.shape)
        places = along, np.broadcast_to(self.away * cells, along.shape), np.zeros_like(along)
        return procedurals.wear_breakup(*places, 3), procedurals.wear_flakes(*places, 3)

    def worn(self, amount=0.3, contrast=6, strength=1.0, ao=None):
        return wear.worn_edges(self.near, ao, *self.fields, amount, contrast, strength)

    def test_nearness_is_a_distance(self):
        """To within a tenth of the reach, which is what makes a bite's depth mean something."""
        profile = self.near[:, 0]
        self.assertAlmostEqual(float(profile[0]), 1, places=2)
        self.assertFalse(profile[self.away[:, 0] >= 1].any())
        np.testing.assert_allclose(profile, np.clip(1 - self.away[:, 0], 0, 1), atol=0.11)
        half = wear.nearness(self.curvature, width=0.5)[:, 0]
        np.testing.assert_allclose(half, np.clip(1 - 2 * self.away[:, 0], 0, 1), atol=0.22)
        live = wear.nearness(np.clip(1 - self.away, 0, 1), baked=False)
        np.testing.assert_allclose(live, np.clip(1 - self.away, 0, 1), atol=1e-6)

    def test_stretches_survive_and_others_go_deep(self):
        worn = self.worn()
        crest = worn[0]
        self.assertTrue(0.25 < (crest > 0.5).mean() < 0.6)
        self.assertGreater((crest < 0.02).mean(), 0.3)
        depth = (worn > 0.5).sum(axis=0) / 90 * 1.3
        self.assertGreater(depth.max(), 0.3)
        self.assertLess(np.median(depth[depth > 0]), depth.max() / 2)
        # The band the old generator draws is as wide everywhere, however strong its noise is.
        noise = self.fields[0] * 0.3 + 0.35  # what its soft noise spans
        even = (wear.edge_wear(self.curvature, None, noise, 0.36, 3, 0.65) > 0.3).sum(axis=0)
        self.assertGreater(even.min(), 0.4 * even.max())

    def test_amount_is_the_share_of_the_edge(self):
        shares = [
            (self.worn(amount)[0] > 0.5).mean() for amount in (0, 0.05, 0.15, 0.3, 0.5, 0.8, 1)
        ]
        self.assertEqual(shares[0], 0)
        self.assertEqual(sorted(shares), shares)
        self.assertLess(shares[1], 0.12)
        self.assertGreater(shares[-1], 0.9)
        self.assertFalse(self.worn(0).any())

    def test_never_off_the_edge_nor_where_it_is_sheltered(self):
        for amount in (0.3, 1):
            self.assertFalse(self.worn(amount, contrast=1)[self.near == 0].any())
            self.assertFalse(self.worn(amount, ao=np.zeros_like(self.near)).any())
        # The edge maps are as bright in an inner corner, which sees half the sky, as on a crest.
        for contrast in (2, 6):
            with self.subTest(contrast=contrast):
                open_, *under = (
                    self.worn(0.5, contrast, ao=np.full_like(self.near, ao))
                    for ao in (1, 0.85, 0.7, 0.55, 0.5)
                )
                np.testing.assert_array_equal(open_, self.worn(0.5, contrast))
                np.testing.assert_allclose(open_, under[0], atol=1e-5)
                some = [worn.sum() / open_.sum() for worn in under[1:]]
                self.assertTrue(0.9 > some[0] > 0.2, some)
                self.assertLess(some[1], 0.12)
                self.assertEqual(some[2], 0)

    def test_strength_evens_it_out_and_contrast_sharpens_the_border(self):
        even = self.worn(strength=0)
        self.assertLess(np.ptp(even, axis=1).max(), 1e-6)
        soft, sharp = (
            ((w > 0.05) & (w < 0.95)).sum() / (w > 0.05).sum()
            for w in (self.worn(contrast=2), self.worn(contrast=12))
        )
        self.assertLess(sharp, 0.4 * soft)

    def test_soft_wear_shines_brightest_on_the_crest(self):
        """Handling polishes a crest and fades out from it: never a patch of its own on the flat."""
        self.fields = self.fields_of(2)
        worn = self.worn(0.4, contrast=2)
        crest = worn[:4].max(axis=0)
        self.assertGreater((crest > 0.5).mean(), 0.4)
        self.assertGreater((crest < 0.02).mean(), 0.1)
        patches = np.maximum(
            worn - np.minimum.accumulate(worn, axis=0) - 0.1, 0
        )  # brighter than on the way in
        self.assertLess(patches.sum(), 0.03 * worn.sum())

    def test_flakes_lie_beside_the_edge_too(self):
        """Specks around the large ones: some wear is cut off from the crest by whole paint."""
        worn = self.worn(0.4, contrast=7) > 0.5
        crest = np.maximum.accumulate(
            ~worn, axis=0
        )  # whole paint somewhere between here and the crest
        apart = (worn & crest).sum()
        self.assertGreater(apart, 0.03 * worn.sum())
        self.assertLess(apart, 0.6 * worn.sum())

    def test_a_field_it_does_not_need_may_be_missing(self):
        rub, flakes = self.fields
        for contrast, given in ((2.5, (rub, None)), (4, (None, flakes))):
            self.assertEqual(wear.torn(contrast), float(given[0] is None))
            np.testing.assert_array_equal(
                self.worn(contrast=contrast),
                wear.worn_edges(self.near, None, *given, 0.3, contrast, 1.0),
            )

    def test_a_chip_thinner_than_a_texel_is_a_faint_mark(self):
        """Wide texels show what the fine ones under them add up to, not a row of hard dots."""
        # Flakes as wide as the band is deep, as on something hand-held.
        self.fields = self.fields_of(1)
        wide = 30  # rows to a texel: a small picture has two or three across the band
        seen = self.worn(0.3, 7).reshape(-1, wide, 4000).mean(1)
        near = self.near[wide // 2 :: wide]
        fields = [field[wide // 2 :: wide] for field in self.fields]
        texels = 89 / 1.3 / wide
        hard, drawn = (
            wear.worn_edges(near, None, *fields, 0.3, 7, 1.0, across) for across in (None, texels)
        )
        miss = [float(np.sqrt(((values - seen)[:3] ** 2).mean())) for values in (drawn, hard)]
        self.assertLess(miss[0], 0.82 * miss[1])
        # Enough texels to draw it as it is.
        np.testing.assert_array_equal(
            self.worn(), wear.worn_edges(self.near, None, *self.fields, 0.3, 6, 1.0, 40)
        )

    def test_a_little_less_with_the_same_seed_lies_inside(self):
        """A ring of primer: the topcoat broke off in the same places, a little further out."""
        for contrast in (2, 7):
            core, ring = self.worn(0.25, contrast), self.worn(0.33, contrast)
            self.assertTrue((ring >= core - 1e-6).all())
            self.assertGreater((ring > 0.5).sum(), 1.2 * (core > 0.5).sum())


if __name__ == "__main__":
    unittest.main()
