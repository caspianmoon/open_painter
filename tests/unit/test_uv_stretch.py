"""The UV stretch measure: what counts as a layout that does not follow its surface."""

import importlib.util
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def load():
    # Pure NumPy: loaded by path, without the add-on package (which needs bpy).
    spec = importlib.util.spec_from_file_location(
        "uv_stretch_under_test", ROOT / "src/open_painter/geometry/uv_stretch.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


uvs = load()


def quad(origin, along, across, uv_origin, uv_along, uv_across):
    """Two triangles of a parallelogram on the surface and of its picture in UV space."""
    origin, along, across = (np.array(v, np.float64) for v in (origin, along, across))
    uv_origin, uv_along, uv_across = (
        np.array(v, np.float64) for v in (uv_origin, uv_along, uv_across)
    )
    corners = [origin, origin + along, origin + along + across, origin + across]
    mapped = [
        uv_origin,
        uv_origin + uv_along,
        uv_origin + uv_along + uv_across,
        uv_origin + uv_across,
    ]
    return (
        [[corners[0], corners[1], corners[2]], [corners[0], corners[2], corners[3]]],
        [[mapped[0], mapped[1], mapped[2]], [mapped[0], mapped[2], mapped[3]]],
    )


def join(*quads):
    positions = np.array([triangle for quad_ in quads for triangle in quad_[0]])
    uv = np.array([triangle for quad_ in quads for triangle in quad_[1]])
    return positions, uv


def box(size, layout):
    """A box of the given size. ``layout`` gives each of its six faces its UV rectangle
    (origin, width, height) from the face's own (width, height) on the surface."""
    x, y, z = size
    faces = [  # origin, along, across
        ((0, 0, 0), (x, 0, 0), (0, y, 0)),
        ((0, 0, z), (x, 0, 0), (0, y, 0)),
        ((0, 0, 0), (x, 0, 0), (0, 0, z)),
        ((0, y, 0), (x, 0, 0), (0, 0, z)),
        ((0, 0, 0), (0, y, 0), (0, 0, z)),
        ((x, 0, 0), (0, y, 0), (0, 0, z)),
    ]
    quads = []
    for index, (origin, along, across) in enumerate(faces):
        width, height = np.linalg.norm(along), np.linalg.norm(across)
        (u, v), w, h = layout(index, width, height)
        quads.append(quad(origin, along, across, (u, v), (w, 0), (0, h)))
    return join(*quads)


def cube_layout(index, width, height):
    """Every face the same square, as on a cube that was scaled into this box."""
    return (0.02 + 0.33 * (index % 3), 0.02 + 0.5 * (index // 3)), 0.3, 0.3


def even_layout(scale):
    def layout(index, width, height):
        return (0.3 * (index % 3), 0.5 * (index // 3)), width * scale, height * scale

    return layout


class Stretch(unittest.TestCase):
    def test_an_even_layout_has_stretch_one_whatever_its_scale_and_turn(self):
        positions, uv = quad((1, 2, 3), (0.4, 0, 0), (0, 0.1, 0), (0.2, 0.2), (0.4, 0), (0, 0.1))
        self.assertTrue(np.allclose(uvs.ratios(positions, uv)[0], 1))
        # Scaled, turned by 30 degrees and mirrored in UV space: still even.
        c, s = np.cos(np.pi / 6) * 3, np.sin(np.pi / 6) * 3
        positions, uv = quad(
            (0, 0, 0), (0.4, 0, 0), (0, 0.1, 0), (0.5, 0.5), (0.4 * c, 0.4 * s), (0.1 * s, -0.1 * c)
        )
        self.assertTrue(np.allclose(uvs.ratios(positions, uv)[0], 1))
        self.assertIsNone(uvs.stretched(positions, uv))

    def test_stretch_is_how_many_times_more_texture_one_way(self):
        # A board of 3 by 1 in a square of UV space: three times more texture across it.
        positions, uv = quad((0, 0, 0), (3, 0, 0), (0, 1, 0), (0, 0), (1, 0), (0, 1))
        stretch, surface, texture = uvs.ratios(positions, uv)
        self.assertTrue(np.allclose(stretch, 3))
        self.assertTrue(np.allclose(surface, 1.5) and np.allclose(texture, 0.5))
        self.assertAlmostEqual(uvs.stretched(positions, uv), 3)
        # The same the other way round, and for a surface that does not lie along the axes.
        positions, uv = quad((0, 0, 0), (0, 2, 2), (5, 0, 0), (0, 0), (0, 1), (1, 0))
        self.assertTrue(np.allclose(uvs.ratios(positions, uv)[0], 5 / np.sqrt(8)))

    def test_a_sheared_layout_is_stretched(self):
        # A square whose UV picture leans over: the diagonal one way is far longer.
        positions, uv = quad((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0), (1, 0), (3, 1))
        stretch = uvs.ratios(positions, uv)[0]
        self.assertTrue(np.allclose(stretch, stretch[0]) and stretch[0] > 9)

    def test_a_face_without_area_is_not_counted(self):
        # Collapsed in UV space, and collapsed on the surface: neither is a stretch.
        flat = quad((0, 0, 0), (1, 0, 0), (0, 1, 0), (0.5, 0.5), (0, 0), (0, 0))
        line = quad((0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 0), (1, 0), (0, 1))
        for positions, uv in (flat, line):
            self.assertTrue((uvs.ratios(positions, uv)[0] == 0).all())
            self.assertEqual(uvs.measure(positions, uv), (1.0, 0.0, 0.0))
            self.assertIsNone(uvs.stretched(positions, uv))

    def test_a_scaled_cube_keeps_the_cubes_layout_and_is_stretched(self):
        # A cover board: 238 by 183 by 2 mm, every face a square of UV space.
        positions, uv = box((0.238, 0.183, 0.002), cube_layout)
        worst, of_surface, of_texture = uvs.measure(positions, uv)
        self.assertAlmostEqual(worst, 0.238 / 0.002, places=6)
        # The four edges are a fiftieth of the surface and take two thirds of the texture.
        self.assertLess(of_surface, 0.03)
        self.assertAlmostEqual(of_texture, 4 / 6, places=6)
        self.assertAlmostEqual(uvs.stretched(positions, uv), 119, places=6)
        # Laid out in its own proportions it is even, at any texel density.
        for scale in (0.5, 3.0):
            self.assertIsNone(uvs.stretched(*box((0.238, 0.183, 0.002), even_layout(scale))))

    def test_stretch_on_a_tenth_of_the_surface_counts(self):
        # Even faces, and one stretched face of the same density: it holds this share of both.
        def mesh(share):
            even = quad(
                (0, 0, 0), (1, 0, 0), (0, 1 - share, 0), (0, 0), (0.5, 0), (0, 0.5 * (1 - share))
            )
            lean = quad((0, 2, 0), (4, 0, 0), (0, share / 4, 0), (0.5, 0.5), (0.25, 0), (0, share))
            return join(even, lean)

        worst, of_surface, of_texture = uvs.measure(*mesh(0.08))
        self.assertAlmostEqual(worst, 64)
        self.assertAlmostEqual(of_surface, 0.08)
        self.assertAlmostEqual(of_texture, 0.08)
        self.assertIsNone(uvs.stretched(*mesh(0.08)))
        self.assertAlmostEqual(uvs.stretched(*mesh(0.12)), 64)

    def test_stretch_on_little_surface_counts_when_it_takes_a_third_of_the_texture(self):
        def mesh(side):
            # A large even face, and a sliver that is 1 by 0.01 on the surface in a UV square.
            even = quad((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0), (0.5, 0), (0, 0.5))
            sliver = quad((0, 2, 0), (1, 0, 0), (0, 0.01, 0), (0.5, 0.5), (side, 0), (0, side))
            return join(even, sliver)

        worst, of_surface, of_texture = uvs.measure(*mesh(0.3))
        self.assertAlmostEqual(worst, 100)
        self.assertLess(of_surface, 0.01)
        self.assertAlmostEqual(of_texture, 0.09 / 0.34)
        self.assertIsNone(uvs.stretched(*mesh(0.3)))
        self.assertAlmostEqual(uvs.stretched(*mesh(0.4)), 100)

    def test_a_uv_sphere_is_not_called_stretched(self):
        # Longitude and latitude as U and V, as Blender's own sphere has them: twice as much
        # texture along the equator as across it, and caps that are stretched and small.
        rings, segments = 32, 64
        positions, uv = [], []

        def point(i, j):
            latitude, longitude = np.pi * (i / rings - 0.5), 2 * np.pi * j / segments
            return (
                np.cos(latitude) * np.cos(longitude),
                np.cos(latitude) * np.sin(longitude),
                np.sin(latitude),
            )

        for i in range(rings):
            for j in range(segments):
                corners = [(i, j), (i, j + 1), (i + 1, j + 1), (i + 1, j)]
                for triangle in ((0, 1, 2), (0, 2, 3)):
                    positions.append([point(*corners[k]) for k in triangle])
                    uv.append([(corners[k][1] / segments, corners[k][0] / rings) for k in triangle])
        worst, of_surface, of_texture = uvs.measure(np.array(positions), np.array(uv))
        self.assertGreater(worst, uvs.STRETCHED)
        self.assertTrue(0 < of_surface < uvs.SURFACE_SHARE, of_surface)
        self.assertTrue(0 < of_texture < uvs.TEXTURE_SHARE, of_texture)
        self.assertIsNone(uvs.stretched(np.array(positions), np.array(uv)))
        equator = uvs.ratios(np.array(positions), np.array(uv))[0][rings // 2 * segments * 2]
        self.assertAlmostEqual(equator, 2, places=1)

    def test_how_far_a_uv_unit_reaches(self):
        """Along the longer of its two directions, whichever way the layout is turned or mirrored."""
        turn = np.array([[np.cos(0.4), np.sin(0.4)], [-np.sin(0.4), np.cos(0.4)]])
        wide = quad((0, 0, 0), (2, 0, 0), (0, 1, 0), (0, 0), (0.5, 0), (0, 0.5))  # 4 and 2 a unit
        for name, change in (
            ("as laid out", np.eye(2)),
            ("turned", turn),
            ("mirrored", np.diag([-1.0, 1.0])),
        ):
            with self.subTest(name):
                np.testing.assert_allclose(uvs.lengths(wide[0], np.array(wide[1]) @ change), 4)
        small = quad((0, 0, 3), (0, 0.3, 0), (0.4, 0, 0.3), (0, 0), (0, 0.1), (0.1, 0))
        np.testing.assert_allclose(uvs.lengths(small[0], small[1]), 5)
        # Nothing is drawn on a face without area in the layout, and no number may come out of it.
        flat = np.array(wide[1]) * (1, 0)
        np.testing.assert_array_equal(uvs.lengths(wide[0], flat), 0)
        np.testing.assert_array_equal(uvs.lengths(np.zeros((2, 3, 3)), wide[1]), 0)

    def test_limits(self):
        self.assertEqual((uvs.STRETCHED, uvs.SURFACE_SHARE), (2.5, 0.1))
        self.assertAlmostEqual(uvs.TEXTURE_SHARE, 1 / 3)
        # Twice as much one way is a relaxed strip, not a stretched face.
        positions, uv = quad((0, 0, 0), (2, 0, 0), (0, 1, 0), (0, 0), (1, 0), (0, 1))
        self.assertIsNone(uvs.stretched(positions, uv))
        positions, uv = quad((0, 0, 0), (2.6, 0, 0), (0, 1, 0), (0, 0), (1, 0), (0, 1))
        self.assertAlmostEqual(uvs.stretched(positions, uv), 2.6)


if __name__ == "__main__":
    unittest.main()
