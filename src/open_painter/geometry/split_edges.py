"""Edges that a file format cut open, and the vertices that are two copies of one.

glTF, and FBX as many tools write it, store a vertex once for every normal and UV it has. A
mesh read from such a file is cut along every hard edge and UV seam: a pistol of 13 parts
arrives as 290 loose pieces. Its surface is still whole, because along a cut the open edges of
the two sides lie exactly on one another. The mesh itself is never changed here.
"""

import numpy as np

SAME = 1e-6  # two points are one when they lie this close, as a share of the mesh's size


def copies(points, edges, faces):
    """Vertex pairs (N, 2) that a cut made of one vertex.

    ``faces`` is the number of faces on each edge. Only open edges count, and only where exactly
    two lie on one another along their whole length: closed parts that touch stay apart, and so
    do parts that meet at a corner or stack several open borders on one line.
    """
    none = np.empty((0, 2), np.int64)
    ends = np.asarray(edges, np.int64)[np.asarray(faces) == 1]
    if len(ends) < 2:
        return none
    points = np.asarray(points, np.float64)
    cell = max(float(np.ptp(points, axis=0).max()) * SAME, 1e-30)
    rim, slot = np.unique(ends, return_inverse=True)
    places = np.unique(np.round(points[rim] / cell), axis=0, return_inverse=True)[1].reshape(-1)
    sides = places[slot.reshape(-1, 2)]
    # Both edges of a pair run the same way: from the lower place to the higher.
    turned = sides[:, 0] > sides[:, 1]
    ends[turned], sides[turned] = ends[turned][:, ::-1], sides[turned][:, ::-1]
    order = np.lexsort((sides[:, 1], sides[:, 0]))
    ends, sides = ends[order], sides[order]
    start = np.flatnonzero(np.r_[True, (sides[1:] != sides[:-1]).any(axis=1)])
    size = np.diff(np.r_[start, len(ends)])
    first = start[(size == 2) & (sides[start, 0] != sides[start, 1])]
    pairs = np.stack((ends[first], ends[first + 1]), axis=2).reshape(-1, 2)
    return pairs[pairs[:, 0] != pairs[:, 1]]


def of_triangles(points, triangles):
    """``copies`` of a triangle list: an edge inside a polygon lies between two of its triangles."""
    corners = np.asarray(triangles, np.int64)[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    keys, faces = np.unique(corners.min(1) * len(points) + corners.max(1), return_counts=True)
    return copies(points, np.stack(np.divmod(keys, len(points)), axis=1), faces)


def of(mesh):
    """``copies`` of a Blender mesh."""
    points = np.empty((len(mesh.vertices), 3), np.float32)
    mesh.vertices.foreach_get("co", points.ravel())
    edges = np.empty((len(mesh.edges), 2), np.int32)
    mesh.edges.foreach_get("vertices", edges.ravel())
    on = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("edge_index", on)
    return copies(points, edges, np.bincount(on, minlength=len(edges)))
