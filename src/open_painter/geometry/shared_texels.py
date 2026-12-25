"""Which of the faces that share a texel a bake should follow: the side in plain sight.

A layout saves room by laying the buried back of a plate over its front, or an inner shell over
the outer one. Faces bake one after another, so such a texel kept whichever came last, and the
front of a lock could show the black occlusion of the side that lies against the wood. Of two
sides over one another, the one that is far more closed in now bakes first, and the other over
it. Sides that are about equally open, such as the two halves of a mirrored part, keep the
order of the file.
"""

import hashlib
from collections import OrderedDict, namedtuple

import numpy as np

from . import uv_overlap

POINTS = 48  # places looked out from on each side of an overlap
FEWEST = 8  # the same where a layout has so many sides that the model would take seconds
BUDGET = 48_000  # places on all the sides together; a layout that needs more keeps the file's order
RAYS = 16  # directions looked in from each
CLOSED = 0.6  # a side gives way when it is less open than this share of the side it lies on
NEAR = 0.1  # room in front of a face counts up to this share of the model's size
KEPT = 4  # layouts whose answer is remembered: every map of a bake asks about the same one

_answers = OrderedDict()

# One mesh of the layout. ``points`` (V, 3) in the world, ``triangles`` (T, 3) the corners' vertices
# of the faces that bake, ``uv`` (T, 3, 2), ``polygon`` (T,) the face each belongs to out of
# ``faces``, ``every`` (A, 3) all the triangles that block the view, and ``islands()`` the UV island
# of each face, asked for only where faces overlap.
Surface = namedtuple("Surface", "points triangles uv polygon faces every mirrored islands")


def of_mesh(mesh, matrix, slots, layer, uv=None):
    """The ``Surface`` of an evaluated mesh whose faces in ``slots`` bake into the UV map ``layer``.

    ``uv`` (corners, 2) stands in for the values of that map, as for the tile of a UDIM set.
    """
    from .pieces import islands
    from .snapshots import _triangle_arrays

    if layer is None or not len(mesh.polygons):
        return None
    mesh.calc_loop_triangles()
    every, loops, material, polygon = _triangle_arrays(mesh)
    chosen = np.isin(material, np.fromiter(slots, np.int32, len(slots)))
    if uv is None:
        uv = np.empty((len(mesh.loops), 2), np.float32)
        layer.data.foreach_get("uv", uv.ravel())
    points = np.empty((len(mesh.vertices), 3), np.float32)
    mesh.vertices.foreach_get("co", points.ravel())
    world = np.asarray(matrix, np.float64)
    return Surface(
        points @ world[:3, :3].T + world[:3, 3],
        every[chosen],
        np.asarray(uv, np.float32)[loops[chosen]],
        polygon[chosen],
        len(mesh.polygons),
        every,
        bool(np.linalg.det(world[:3, :3]) < 0),
        lambda: islands(mesh, layer.name),
    )


def _directions():
    """``RAYS`` directions over a hemisphere around +Z, closer together where the face looks."""
    turn = np.arange(RAYS) * np.pi * (3 - np.sqrt(5))
    out = np.sqrt((np.arange(RAYS) + 0.5) / RAYS)
    return np.stack((out * np.cos(turn), out * np.sin(turn), np.sqrt(1 - out * out)), axis=1)


def _openness(corners, area, tree, size, places):
    """How freely the triangles ``corners`` (N, 3, 3) look out, from 0 (buried) to 1 (nothing near).

    Half of it is the share of the view that leaves the model, half the room in front: the
    inside of a closed case has room but no way out, and a face in a closed hall no way out
    but far more room than one that lies against its neighbour.
    """
    from mathutils import Vector

    total = np.cumsum(area)
    if not len(total) or total[-1] <= 0:
        return 0.0
    index = np.arange(places)
    chosen = np.searchsorted(total, (index + 0.5) / places * total[-1]).clip(0, len(total) - 1)
    a, b = (index * 0.7548776662466927) % 1, (index * 0.5698402909980532) % 1
    over = a + b > 1
    a, b = np.where(over, 1 - a, a), np.where(over, 1 - b, b)
    first, second, third = corners[chosen].transpose(1, 0, 2)
    normal = np.cross(second - first, third - first)
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-30)
    along = second - first
    along /= np.maximum(np.linalg.norm(along, axis=1, keepdims=True), 1e-30)
    across = np.cross(normal, along)
    origin = (
        first + a[:, None] * (second - first) + b[:, None] * (third - first) + normal * size * 1e-5
    )
    spin = index * np.pi * (3 - np.sqrt(5))
    local, near, seen = _directions(), size * NEAR, 0.0
    for i in range(places):
        cos, sin = np.cos(spin[i]), np.sin(spin[i])
        x, y = local[:, 0] * cos - local[:, 1] * sin, local[:, 0] * sin + local[:, 1] * cos
        rays = x[:, None] * along[i] + y[:, None] * across[i] + local[:, 2:] * normal[i]
        start = Vector(origin[i])
        for ray in rays.tolist():
            distance = tree.ray_cast(start, Vector(ray))[3]
            seen += 1 if distance is None else 0.5 * min(distance / near, 1)
    return seen / (places * RAYS)


def _signature(surfaces, texel):
    digest = hashlib.blake2b(np.float64(texel).tobytes(), digest_size=16)
    for surface in surfaces:
        if surface is None:
            digest.update(b"none")
            continue
        for values in (
            np.int64([surface.faces, surface.mirrored]),
            surface.points,
            surface.triangles,
            surface.uv,
            surface.polygon,
            surface.every,
        ):
            digest.update(np.ascontiguousarray(values))
    return digest.digest()


def giving_way(surfaces, texel):
    """Per surface, for each of its faces whether it gives the texels it shares to a side in sight.

    ``surfaces`` holds a ``Surface`` or None per mesh of one layout, ``texel`` is the width of a
    texel in UV units. Returns one bool array per surface (None for None), or None when no face
    gives way, which is nearly always so.
    """
    key = _signature(surfaces, texel)
    if key in _answers:
        _answers.move_to_end(key)
        return _answers[key]
    answer = _answers[key] = _giving_way(surfaces, texel)
    while len(_answers) > KEPT:
        _answers.popitem(last=False)
    return answer


def _giving_way(surfaces, texel):
    held = [surface for surface in surfaces if surface is not None and len(surface.triangles)]
    if not held:
        return None
    count = [len(surface.triangles) for surface in held]
    owner = np.repeat(np.arange(len(held)), count)
    faces = max(surface.faces for surface in held)
    face = owner * faces + np.concatenate([surface.polygon for surface in held])
    uv = np.concatenate([surface.uv for surface in held]).astype(np.float64)
    edge, other = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    turned = edge[:, 0] * other[:, 1] - edge[:, 1] * other[:, 0]
    real = np.flatnonzero(np.abs(turned) > 1e-12)
    try:
        partial, stacked, _ = uv_overlap.overlaps(uv[real], eps=texel / 4, exclude_same=face[real])
    except ValueError:  # a layout too large to compare exactly bakes as it always did
        return None
    pairs = real[np.concatenate((partial, stacked), axis=1)]
    if not pairs.shape[1]:
        return None
    # An island laid flat has two sides where a solid part was unwrapped from one direction:
    # which way round a face lies in the layout tells its front from its back.
    island = np.concatenate([surface.islands()[surface.polygon] for surface in held])
    side = ((owner * (int(island.max()) + 1) + island) * 2 + (turned > 0))[pairs]
    apart = side[0] != side[1]
    pairs, side = pairs[:, apart], side[:, apart]
    if not pairs.shape[1]:
        return None
    members, of = np.concatenate(pairs), np.concatenate(side)
    names, of = np.unique(of, return_inverse=True)
    places = min(BUDGET // len(names), POINTS)
    if places < FEWEST:  # thousands of cards over one another, such as leaves
        return None

    from mathutils.bvhtree import BVHTree

    offset = np.cumsum([0, *(len(surface.points) for surface in held)])
    points = np.concatenate([surface.points for surface in held])
    every = np.concatenate([surface.every + at for surface, at in zip(held, offset)])
    corners = np.concatenate(
        [
            surface.points[surface.triangles[:, ::-1] if surface.mirrored else surface.triangles]
            for surface in held
        ]
    )
    area = np.linalg.norm(
        np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1
    )
    size = max(float(np.linalg.norm(np.ptp(points, axis=0))), 1e-9)
    tree = BVHTree.FromPolygons(points.tolist(), every.tolist(), all_triangles=True)
    order = np.argsort(of, kind="stable")
    openness = np.array(
        [
            _openness(corners[own], area[own], tree, size, places)
            for own in map(
                np.unique, np.split(members[order], np.flatnonzero(np.diff(of[order])) + 1)
            )
        ]
    )
    first, second = openness[of.reshape(2, -1)]
    yields = np.zeros(faces * len(held), bool)
    yields[face[pairs[0][first < CLOSED * second]]] = True
    yields[face[pairs[1][second < CLOSED * first]]] = True
    if not yields.any():
        return None
    each = iter(yields.reshape(len(held), faces))
    return [
        None
        if surface is None
        else next(each)[: surface.faces]
        if len(surface.triangles)
        else np.zeros(surface.faces, bool)
        for surface in surfaces
    ]


def of_targets(ts, targets, n):
    """``giving_way`` for the evaluated ``snapshots.targets`` of a set baked at ``n`` texels."""
    from ..core.udim import source_uv

    return giving_way(
        [
            of_mesh(
                target["mesh"],
                target["object"].matrix_world,
                target["slots"],
                source_uv(target["mesh"], ts),
                target["uv"],
            )
            for target in targets
        ],
        1 / n,
    )


def in_order(ts, targets, n):
    """The evaluated ``snapshots.targets`` of a set as passes to draw, sides in sight last."""
    yields = of_targets(ts, targets, n)
    if yields is None:
        return targets
    fields = ("tri_indices", "tri_vertices", "tri_loops", "tri_polygons", "tri_material")
    passes = []
    for first in (True, False):
        for target, faces in zip(targets, yields):
            chosen = faces[target["tri_polygons"]] == first
            if chosen.any():
                part = type(target)(
                    {key: value for key, value in target.items() if key != "triangles"}
                )
                part.update({field: target[field][chosen] for field in fields})
                passes.append(part)
    return passes
