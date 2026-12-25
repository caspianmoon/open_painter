"""Which points of a mesh hang together: the shells and UV islands are built on it."""

import unittest
from unittest.mock import patch

import numpy as np

from open_painter.geometry import pieces


def one_by_one(count, pairs):
    """For each point the lowest one it reaches, found the slow and simple way."""
    near = [[] for _ in range(count)]
    for a, b in pairs:
        near[a].append(b)
        near[b].append(a)
    lowest = np.full(count, -1)
    for start in range(count):
        waiting = [start] if lowest[start] < 0 else []
        while waiting:
            point = waiting.pop()
            if lowest[point] < 0:
                lowest[point] = start
                waiting += near[point]
    return lowest


class Joined(unittest.TestCase):
    def test_the_lowest_point_of_every_group(self):
        rng = np.random.default_rng(8)
        for case in range(60):
            count = int(rng.integers(1, 60))
            pairs = rng.integers(0, count, (int(rng.integers(0, 70)), 2))
            np.testing.assert_array_equal(
                pieces.joined(count, pairs), one_by_one(count, pairs), err_msg=str(case)
            )

    def test_a_long_strip_takes_a_few_rounds(self):
        # A hose or a wire: every point hangs on two others, in whatever order the file has them.
        count = 20_000
        order = np.random.default_rng(1).permutation(count)
        with patch.object(pieces.np, "array_equal", wraps=np.array_equal) as rounds:
            label = pieces.joined(count, np.stack((order[:-1], order[1:]), axis=1))
        self.assertFalse(label.any())
        self.assertLess(rounds.call_count, 30)


if __name__ == "__main__":
    unittest.main()
