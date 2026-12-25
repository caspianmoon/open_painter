"""Vertices that a file format copied along hard edges and UV seams, told from parts that touch."""

import unittest

import numpy as np

from open_painter.geometry.split_edges import copies, of_triangles

CORNERS = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
FACES = np.array(
    [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
)


def whole(offset=(0, 0, 0)):
    """A closed cube: eight vertices, every edge on two faces."""
    return CORNERS + offset, FACES


def cut(offset=(0, 0, 0)):
    """The same cube as glTF stores it with hard edges: each face has its own four vertices."""
    return CORNERS[FACES.ravel()] + offset, np.arange(24).reshape(-1, 4)


def together(*solids):
    base, points, faces = 0, [], []
    for p, f in solids:
        points.append(p)
        faces.append(f + base)
        base += len(p)
    return np.concatenate(points), np.concatenate(faces)


def shells(points, faces):
    """(vertex pairs joined, shell of every face)."""
    sides = np.sort(np.stack((faces, np.roll(faces, -1, axis=1)), axis=2).reshape(-1, 2), axis=1)
    edges, uses = np.unique(sides, axis=0, return_counts=True)
    pairs = copies(points, edges, uses)
    label = np.arange(len(points))
    for _ in range(len(points)):
        for a, b in np.concatenate((edges, pairs)):
            label[[a, b]] = min(label[a], label[b])
    return pairs, label[faces[:, 0]]


class SplitEdges(unittest.TestCase):
    def test_a_whole_mesh_has_no_copies(self):
        pairs, owner = shells(*whole())
        self.assertEqual((len(pairs), len(set(owner))), (0, 1))

    def test_a_cut_cube_is_one_shell(self):
        points, faces = cut()
        pairs, owner = shells(points, faces)
        self.assertEqual(len(set(owner)), 1)
        self.assertEqual(len(pairs), 24)  # both ends of twelve edges
        np.testing.assert_array_equal(points[pairs[:, 0]], points[pairs[:, 1]])

    def test_closed_parts_that_touch_stay_apart(self):
        pairs, owner = shells(*together(whole(), whole((1, 0, 0))))
        self.assertEqual((len(pairs), len(set(owner))), (0, 2))

    def test_cut_parts_that_touch_stay_apart(self):
        points, faces = together(cut(), cut((1, 0, 0)))
        # In a file's order the borders of the two cubes come mixed.
        order = np.random.default_rng(7).permutation(len(points))
        _, owner = shells(points[order], np.argsort(order)[faces])
        # The two faces that lie on one another have four borders on each edge: which belong
        # together cannot be told, so they join nothing. Every other face keeps to its cube.
        first, second = owner[[0, 2, 3, 4, 5]], owner[[7, 8, 9, 10, 11]]
        self.assertEqual((len(set(first)), len(set(second))), (1, 1))
        self.assertNotEqual(first[0], second[0])

    def test_cut_parts_that_meet_at_a_corner_stay_apart(self):
        _, owner = shells(*together(cut(), cut((1, 1, 1))))
        self.assertEqual(len(set(owner)), 2)

    def test_an_edge_joins_only_along_its_whole_length(self):
        square = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
        half = np.array([[1, 0, 0], [2, 0, 0], [2, 0.5, 0], [1, 0.5, 0]], float)
        quad = np.arange(4).reshape(1, 4)
        self.assertEqual(len(shells(*together((square, quad), (half, quad)))[0]), 0)
        beside = square + (1, 0, 0)
        self.assertEqual(len(shells(*together((square, quad), (beside, quad)))[0]), 2)

    def test_size_and_rounding_do_not_matter(self):
        points, faces = cut((3, -2, 5))
        noise = np.random.default_rng(4).uniform(-1e-9, 1e-9, points.shape)
        for scale in (1e-3, 1, 1e3):
            with self.subTest(scale=scale):
                self.assertEqual(len(set(shells((points + noise) * scale, faces)[1])), 1)

    def test_an_edge_without_length_joins_nothing(self):
        points = np.zeros((4, 3))
        self.assertEqual(len(copies(points, [[0, 1], [2, 3]], [1, 1])), 0)

    def test_a_triangle_list_gives_the_same_pairs(self):
        # The edge inside a square lies on two triangles, so it is no rim.
        points, faces = cut()
        expected = shells(points, faces)[0]
        for order in ([0, 1, 2, 0, 2, 3], [1, 2, 3, 1, 3, 0]):
            with self.subTest(order=order):
                pairs = of_triangles(points, faces[:, order].reshape(-1, 3))
                self.assertEqual(
                    set(map(frozenset, pairs.tolist())), set(map(frozenset, expected.tolist()))
                )
        # Closed parts have no rim, not even where they touch along an edge.
        for points, faces in (whole(), together(whole(), whole((1, 1, 0)))):
            triangles = faces[:, [0, 1, 2, 0, 2, 3]].reshape(-1, 3)
            self.assertEqual(len(of_triangles(points, triangles)), 0)

    def test_loose_and_shared_edges_are_left_alone(self):
        points = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 0], [1, 0, 0]], float)
        for uses in ([0, 0], [2, 2], [1, 2], [1, 0]):
            with self.subTest(uses=uses):
                self.assertEqual(len(copies(points, [[0, 1], [2, 3]], uses)), 0)
        self.assertEqual(copies(points, [[0, 1], [3, 2]], [1, 1]).tolist(), [[0, 2], [1, 3]])


if __name__ == "__main__":
    unittest.main()
