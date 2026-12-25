"""Which faces the edge bake treats as the crest of a rounded edge or as a rim, and which it must not."""

import unittest
from unittest.mock import patch

import numpy as np

from open_painter.baking import crests

REACH = 0.05


def drawn(points, closed=False, length=1.0, rows=4, turn=None):
    """A profile (N, 2) in X and Z drawn out along Y: vertices, triangles, and each triangle's step."""
    points = np.asarray(points, np.float64)
    count, steps = len(points), len(points) if closed else len(points) - 1
    y = np.linspace(0, length, rows + 1)
    vertices = np.array([(x, along, z) for along in y for x, z in points])
    triangles, step = [], []
    for row in range(rows):
        for i in range(steps):
            a, b = row * count + i, row * count + (i + 1) % count
            triangles += [(a, b, b + count), (a, b + count, a + count)]
            step += [i, i]
    if turn is not None:
        vertices = vertices @ turn.T
    # Outside is where the profile's left side is: up, when it runs from -X to X.
    return vertices, np.array(triangles), np.array(step)


def corner(radius, angle=90.0, flat=0.4, segments=4):
    """A flat, a bend outward by ``angle``, and a second flat."""
    turn = np.linspace(0, np.radians(angle), segments + 1)
    points = np.stack((np.sin(turn), np.cos(turn)), 1) * radius
    start = points[0] - (flat, 0)
    end = points[-1] + flat * np.array([np.cos(turn[-1]), -np.sin(turn[-1])])
    return np.vstack((start, points, end))


def sheet(thickness, width=1.0):
    """A closed box section, long in X: its two ends are the rims of a thin plate."""
    return [(0, 0), (0, thickness), (width, thickness), (width, 0)]


def read(points, reach=REACH, **settings):
    vertices, triangles, step = drawn(points, **settings)
    value, lean, side = crests.edges(vertices, triangles, reach)
    return np.sqrt(value.max(axis=1)), lean, side, step


class Crests(unittest.TestCase):
    def test_a_bevel_is_worth_what_a_hard_edge_is(self):
        # What the bake shows on the crest of a right angle: smootherstep of the sine of 45 degrees.
        t = np.sin(np.radians(45))
        hard = np.sqrt(t**3 * (t * (6 * t - 15) + 10))
        for segments in (1, 2, 3, 8):
            value, lean, side, step = read(corner(0.02, segments=segments))
            bevel = (step > 0) & (step <= segments)
            np.testing.assert_allclose(value[bevel], hard, atol=0.02, err_msg=str(segments))
            self.assertGreater(lean[bevel].min(), 0.95, segments)
            self.assertEqual(value[~bevel].max(), 0, segments)
            self.assertEqual(lean[~bevel].max(), 0, segments)
            # Each half of the bevel turns to the side it lies nearer to.
            if segments > 1:
                np.testing.assert_allclose(side[step == 1], [(0, 0, 1)] * 8, atol=1e-6)
                np.testing.assert_allclose(side[step == segments], [(1, 0, 0)] * 8, atol=1e-6)

    def test_the_way_a_file_cuts_and_turns_the_mesh_changes_nothing(self):
        spin = np.linalg.qr(np.random.default_rng(5).normal(size=(3, 3)))[0]
        spin *= np.sign(np.linalg.det(spin))
        plain = read(corner(0.02))
        turned = read(corner(0.02), turn=spin)
        np.testing.assert_allclose(turned[0], plain[0], atol=1e-6)
        np.testing.assert_allclose(turned[2], plain[2] @ spin.T, atol=1e-6)
        # A format that stores a vertex once for every normal it has: every step is a piece of its own.
        vertices, triangles, step = drawn(corner(0.02))
        apart = np.unique(
            np.stack((np.repeat(step, 3), triangles.ravel()), 1), axis=0, return_inverse=True
        )
        value, lean, side = crests.edges(vertices[apart[0][:, 1]], apart[1].reshape(-1, 3), REACH)
        np.testing.assert_allclose(np.sqrt(value.max(axis=1)), plain[0], atol=1e-6)
        np.testing.assert_allclose(lean, plain[1], atol=1e-6)

    def test_a_large_side_keeps_its_normal_however_it_is_cut_into_triangles(self):
        points = corner(0.02)
        cut = np.vstack(
            (
                points[:1],
                [points[0] + (points[1] - points[0]) * s for s in (0.2, 0.9, 0.97)],
                points[1:],
            )
        )
        value, _, _, step = read(cut)
        self.assertEqual(value[step < 4].max(), 0)
        whole, _, _, steps = read(points)
        np.testing.assert_allclose(value[step >= 4], whole[steps >= 1], atol=0.02)

    def test_a_slight_bend_is_no_edge(self):
        heights = [read(corner(0.01, angle))[0].max() for angle in (15, 45, 60, 90)]
        self.assertEqual(heights[0], 0)
        self.assertTrue(0 < heights[1] < 0.5 < heights[2] < heights[3], heights)

    def test_what_is_wide_for_the_reach_is_left_as_baked(self):
        # The arc of the bend against the reach: full up to 0.8 of it, nothing from 1.2 on.
        arc = np.pi / 2
        full, half, none = (read(corner(share * REACH / arc))[0].max() for share in (0.7, 1.0, 1.3))
        self.assertGreater(full, 0.88)
        self.assertTrue(0.1 < half < 0.9 * full, half)
        self.assertEqual(none, 0)

    def test_what_is_round_all_over_has_no_edge(self):
        turn = np.linspace(0, 2 * np.pi, 48, endpoint=False)
        ring = np.stack((np.sin(turn), np.cos(turn)), 1)
        for radius in (0.005, 0.02, 0.2):
            value, lean, *_ = read(ring * radius, closed=True)
            self.assertEqual((value.max(), lean.max()), (0, 0), radius)

    def test_hollows_flats_and_hard_edges_are_left_as_baked(self):
        x, z = corner(0.02).T
        for name, points in (
            ("hollow", np.stack((x, -z), 1)),
            ("flat", [(0, 0), (0.5, 0), (1, 0)]),
            ("hard", [(0, 0), (0.5, 0), (0.5, -0.5)]),
        ):
            value, lean, *_ = read(points)
            self.assertEqual((value.max(), lean.max()), (0, 0), name)

    def test_the_rim_of_a_thin_plate_is_an_edge_and_that_of_a_thick_one_is_a_side(self):
        for thickness, low, high in ((0.01, 0.95, 1.0), (0.1, 0.0, 0.0)):
            value, lean, _, step = read(sheet(thickness), closed=True)
            rim = (step == 0) | (step == 2)
            self.assertTrue((value[rim] >= low).all() and (value[rim] <= high).all(), thickness)
            self.assertEqual(value[~rim].max(), 0)
            # Its two sides cancel out in the bake: turned to one of them the rim would vanish.
            self.assertEqual(lean.max(), 0)

    def test_the_flat_of_a_bevelled_rim_is_as_close_to_an_edge_as_its_middle(self):
        def plate(thickness, bevel=0.001):
            top = [(0, bevel), (0, thickness - bevel), (bevel, thickness), (1, thickness)]
            return top + [(1, 0), (bevel, 0)]

        value, _, _, step = read(plate(0.036), closed=True)
        near = value[step == 0] * crests.CREST
        np.testing.assert_allclose(near, 1 - 0.034 / 2 / REACH, atol=0.03)
        # Thinner still it is an edge as a whole, thicker a side of its own.
        self.assertGreater(read(plate(0.012), closed=True)[0][step == 0].min(), 0.9)
        self.assertEqual(read(plate(0.08), closed=True)[0][step == 0].max(), 0)

    def test_the_corner_of_a_large_side_is_no_rim(self):
        # A long front that ends in a point between two bevelled borders. A walk across that point
        # is short, the front itself is not narrow.
        long, front = 3.0, 0.3
        slope = np.array([long, front]) / np.hypot(long, front)
        across = np.array([-slope[1], slope[0]])
        b = 0.004
        flat = np.array([(0, 0), (long, 0), (long, front)])
        low = np.array([(0, -b), (long, -b)])
        high = np.array([(0, 0), (long, front)]) + across * b
        vertices = np.array(
            [(x, y, 0) for x, y in flat]
            + [(x, y, -b) for x, y in low]
            + [(x, y, -b) for x, y in high]
            + [(x, y, -0.5) for x, y in low]
            + [(x, y, -0.5) for x, y in high]
        )
        quads = [(3, 4, 1, 0), (0, 2, 6, 5), (7, 8, 4, 3), (5, 6, 10, 9)]
        triangles = [(0, 1, 2)]
        for p, q, r, s in quads:
            triangles += [(p, q, r), (p, r, s)]
        value, *_ = crests.edges(vertices, np.array(triangles), REACH)
        self.assertGreater(value[1:5].max(), 0.5, "the bevels are edges")
        self.assertEqual(value[0].max(), 0)

    def test_the_wall_of_a_raised_part_is_a_side(self):
        # Its wall runs from a hard edge into a hollow, or is open where it meets what it sits on.
        # The bake sees that edge, and would not if the wall turned to the front.
        for front in (0.05, 0.3):
            box = [(0, 0), (0.002, 0.02), (front, 0.02), (front + 0.002, 0)]
            for name, points in (
                ("open", box),
                ("on a panel", [(-0.6, 0), *box, (front + 0.6, 0)]),
            ):
                value, lean, _, step = read(points)
                walls = np.isin(step, (0, 2) if name == "open" else (1, 3))
                self.assertEqual((value[walls].max(), lean.max()), (0, 0), (name, front))

    def test_the_reaches_of_one_bake_look_at_the_shape_once(self):
        vertices, triangles, _ = drawn(corner(0.02))
        reaches = (REACH / 2, REACH, REACH * 2, REACH * 4)
        plain = [crests.edges(vertices, triangles, reach) for reach in reaches]
        kept = {}
        with patch.object(crests, "_shape", wraps=crests._shape) as shape:
            for reach, expected in zip(reaches, plain):
                for one, other in zip(crests.edges(vertices, triangles, reach, kept), expected):
                    np.testing.assert_array_equal(one, other)
            self.assertEqual(shape.call_count, 1)
            # The mesh may change between two of them: Blender stays usable while the maps bake.
            larger = crests.edges(vertices * 1.5, triangles, REACH, kept)
            self.assertEqual(shape.call_count, 2)
        for one, other in zip(larger, crests.edges(vertices * 1.5, triangles, REACH)):
            np.testing.assert_array_equal(one, other)

    def test_a_scan_is_left_as_baked_without_a_long_look(self):
        vertices, triangles, _ = drawn(corner(0.02))
        for name, limit, looks in (("MOST", 3, 1), ("LARGEST", len(triangles) - 1, 0)):
            kept = {}
            with (
                patch.object(crests, name, limit),
                patch.object(crests, "_shape", wraps=crests._shape) as shape,
            ):
                for reach in (REACH, REACH * 2, REACH * 4):
                    value, lean, _ = crests.edges(vertices, triangles, reach, kept)
                    self.assertEqual((value.max(), lean.max()), (0, 0), name)
                self.assertEqual(shape.call_count, looks, name)

    def test_nothing_to_bake_is_no_error(self):
        value, lean, side = crests.edges(np.zeros((3, 3)), np.array([(0, 1, 2)]), REACH)
        self.assertEqual((value.shape, lean.shape, side.shape), ((1, 3), (1,), (1, 3)))
        self.assertEqual((value.max(), lean.max()), (0, 0))


if __name__ == "__main__":
    unittest.main()
