"""The pieces a mesh falls into: its connected shells, and the islands of its UV layout."""

import numpy as np

from . import split_edges

SAME_UV = 1e-5  # two corners share a place in the layout when their UVs lie this close


def joined(count, pairs):
    """For each of ``count`` points the lowest one it reaches over ``pairs`` (N, 2)."""
    a, b = np.asarray(pairs, np.int64).reshape(-1, 2).T
    label = np.arange(count)
    while True:
        low = np.minimum(label[a], label[b])
        grown = label.copy()
        np.minimum.at(grown, a, low)
        np.minimum.at(grown, b, low)
        # The points that stand for either side join as well: a long strip in any order of its
        # points then takes a few rounds, not one for every link.
        np.minimum.at(grown, label[a], low)
        np.minimum.at(grown, label[b], low)
        grown = grown[grown]
        if np.array_equal(grown, label):
            return label
        label = grown


def numbered(labels):
    """The same groups, numbered from 0 in the order in which they first appear."""
    _, first, inverse = np.unique(labels, return_index=True, return_inverse=True)
    rank = np.empty(len(first), np.int64)
    rank[np.argsort(first)] = np.arange(len(first))
    return rank[inverse]


def _faces(mesh):
    """Where each face's corners start, how many it has, and the vertex at every corner."""
    starts, totals = (np.empty(len(mesh.polygons), np.int32) for _ in range(2))
    mesh.polygons.foreach_get("loop_start", starts)
    mesh.polygons.foreach_get("loop_total", totals)
    corners = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("vertex_index", corners)
    return starts, totals, corners


def shells(mesh):
    """The connected shell of every face, numbered from 0 by its first face.

    A mesh from a glTF file is cut along its hard edges: its shells are those of the whole.
    """
    if not len(mesh.polygons):
        return np.zeros(0, np.int64)
    edges = np.empty((len(mesh.edges), 2), np.int32)
    mesh.edges.foreach_get("vertices", edges.ravel())
    label = joined(len(mesh.vertices), np.concatenate((edges, split_edges.of(mesh))))
    starts, _, corners = _faces(mesh)
    return numbered(label[corners[starts]])


def islands(mesh, uv):
    """The UV island of every face in the UV map named ``uv``, numbered from 0 by its first face.

    Faces lie in one island when they meet at one place on the model and in the layout. The
    mesh's own vertices do not decide: a file format cuts them along hard edges that the
    layout runs across.
    """
    if not len(mesh.polygons):
        return np.zeros(0, np.int64)
    points = np.empty((len(mesh.vertices), 3), np.float32)
    mesh.vertices.foreach_get("co", points.ravel())
    flat = np.empty((len(mesh.loops), 2), np.float32)
    mesh.uv_layers[uv].data.foreach_get("uv", flat.ravel())
    starts, totals, corners = _faces(mesh)

    def places(values, cell):
        cells = np.round(values.astype(np.float64) / cell)
        return np.unique(cells, axis=0, return_inverse=True)[1].reshape(-1)

    on_model = places(points, max(float(np.ptp(points, axis=0).max()) * split_edges.SAME, 1e-30))
    in_layout = places(flat, SAME_UV)
    spot = on_model[corners].astype(np.int64) * (int(in_layout.max()) + 1) + in_layout
    spot = np.unique(spot, return_inverse=True)[1].reshape(-1)
    after = np.arange(1, len(spot) + 1)
    after[starts + totals - 1] = starts
    label = joined(int(spot.max()) + 1, np.stack((spot, spot[after]), axis=1))
    return numbered(label[spot[starts]])
