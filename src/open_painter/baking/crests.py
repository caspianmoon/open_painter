"""Let the edge bake see the crest of rounded edges and the rims of thin parts.

The edge maps compare the normal that Cycles' Bevel node rounds with the shading normal. On a hard
edge they differ most on the crest. A modelled bevel already turns the shading normal, so on its
crest the two agree: the map shows a line on either side of the edge, and next to nothing once the
bevel is half as wide as the reach. On the rim of a thin part the normals of its front and back
cancel out, with the same result. Professional models bevel nearly every edge, so wear that reads
such a map lies beside their edges or is missing.

``harden`` prepares the staged copies for one reach. A face on a rounded edge takes the normal of the
side it lies nearer to, which makes the edge a hard one for Cycles: the map then falls off from it
in space, across UV seams, as from any other. What it is worth on the crest itself, and on a rim, is
written into an attribute that the bake shader adds.

An edge is where a surface turns outward within the reach and is flatter beside that. The shape
decides, not the shading: flat-shaded chamfers count. Hard edges, hollows and what is round all over,
like pipes and balls, stay as they are.
"""

from math import cos, radians
from types import SimpleNamespace

import numpy as np

from ..generators.edge_wear import CREST
from ..geometry import split_edges
from ..geometry.pieces import joined
from ..utils.logging import logger

ATTRIBUTE = "op_crest"
SIDE = cos(radians(3))  # neighbours that turn by less belong to one side of the shape
LEAST = 0.4  # reach / radius below which nothing that counts as an edge can bend
CALM = (0.3, 0.6)  # how much the surface beside an edge still bends, as a share of the edge
WIDE = (0.8, 1.2)  # how far an edge spreads, in reaches: a wider band is a side of its own
# Half the difference between the normals of an edge's two sides: from where it is one, as on a
# corner of 60 degrees, and from where the two begin to cancel out, as on a rim.
TURN, APART = (0.25, 0.5), (0.78, 0.92)
SQUARE = (0.3, 0.6)  # how far a face looks the way its side does: across a square edge not at all
SUNK = 0.25  # the inward turn at which a walk has come into a hollow
STEPS = 64  # triangles one walk crosses at most
MOST = 400_000  # bent triangles; a scan with more keeps the map Cycles bakes
LARGEST = 4 * MOST  # triangles in all, of which the shape is worked out to tell


def _smooth(low, high, value):
    t = np.clip((value - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def _dot(a, b):
    return np.einsum("...i,...i->...", a, b)


def _unit(vectors):
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-30)


def _mates(corners, points, sound):
    """For every side of every triangle the one it shares with a neighbour that faces the same way."""
    start, stop = corners.ravel(), np.roll(corners, -1, axis=1).ravel()
    key = np.minimum(start, stop).astype(np.int64) * points + np.maximum(start, stop)
    order = np.argsort(key, kind="stable")
    first = np.flatnonzero(np.r_[True, key[order[1:]] != key[order[:-1]]])
    pair = first[np.diff(np.r_[first, len(key)]) == 2]
    one, other = order[pair], order[pair + 1]
    fits = (start[one] == stop[other]) & (start[one] != stop[one])
    fits &= sound[one // 3] & sound[other // 3]
    one, other = one[fits], other[fits]
    mate = np.full(len(key), -1, np.int64)
    mate[one], mate[other] = other, one
    return mate, one // 3, other // 3


def _shape(points, triangles):
    """How the surface itself bends, triangle by triangle, and which ones lie side by side."""
    count = len(triangles)
    corners = joined(len(points), split_edges.of_triangles(points, triangles))[triangles]
    place = points[triangles]
    side = np.roll(place, -1, axis=1) - place
    normal = np.cross(side[:, 0], side[:, 1])
    area = np.linalg.norm(normal, axis=1) / 2
    longest = np.maximum(np.sqrt(_dot(side, side).max(axis=1)), 1e-15)
    sound = area > 1e-6 * longest**2
    normal, along = _unit(normal), _unit(side)
    mate, one, other = _mates(corners, len(points), sound)

    # A corner looks the way its largest sides do, however they are triangulated: a flat side keeps
    # its normal up to its border, and the bevel or rim beside it carries the whole turn.
    flat = _dot(normal[one], normal[other]) > SIDE
    sides = joined(count, np.stack((one[flat], other[flat]), axis=1))
    weight = np.bincount(sides, area, count)[sides]
    angle = np.arccos(np.clip(-_dot(along, np.roll(along, 1, axis=1)), -1, 1))
    share = normal[:, None] * (weight[:, None] * angle)[..., None]
    at = corners.ravel()
    look = _unit(
        np.stack([np.bincount(at, share[..., axis].ravel(), len(points)) for axis in range(3)], 1)
    )[corners]

    # Sides and turns of the normal in the triangle's own plane: turn = bending @ side.
    x, y = along[:, 0], np.cross(normal, along[:, 0])
    ax, bx, by = _dot(side[:, 0], x), -_dot(side[:, 2], x), -_dot(side[:, 2], y)
    ax, by = np.where(sound, ax, 1), np.where(sound, by, 1)
    turn_a, turn_b = look[:, 1] - look[:, 0], look[:, 2] - look[:, 0]
    xx, yx = _dot(turn_a, x) / ax, _dot(turn_a, y) / ax
    xy, yy = (_dot(turn_b, x) - xx * bx) / by, (_dot(turn_b, y) - yx * bx) / by
    middle, half, twist = (xx + yy) / 2, (xx - yy) / 2, (xy + yx) / 2
    way = np.arctan2(twist, half)[:, None] / 2
    return SimpleNamespace(
        corners=corners,
        place=place,
        middle=place.mean(axis=1),
        normal=normal,
        along=along,
        inward=np.cross(normal[:, None], along),
        mate=mate,
        width=2 * area / longest,
        bend=np.where(sound, middle + np.hypot(half, twist), 0),  # 1 / radius, outward
        way=x * np.cos(way) + y * np.sin(way),  # where it bends most
    )


def _walk(shape, chosen, way, reach):
    """Straight on from the middle of bent triangles, one ``way``, over the surface up to ``reach``.

    Returns the least bend met and the normal there, how far the bend itself went on, and the flat
    stretches that end at a second edge: (walker, triangle, width). A bend that runs into a hollow
    or up to the end of the surface is a wall and no edge: it never ends (inf).
    """
    triangle, place = chosen.copy(), shape.middle[chosen].copy()
    heading = shape.way[chosen] * way
    calm, normal = shape.bend[chosen].copy(), shape.normal[chosen].copy()
    half = calm / 2
    gone, sunk = np.zeros(len(chosen)), np.zeros(len(chosen))
    spread, second = np.full(len(chosen), np.inf), np.full(len(chosen), np.inf)
    walkers, crossed = [np.empty(0, np.int64)], [np.empty(0, np.int64)]
    live = np.arange(len(chosen))
    for _ in range(STEPS):
        here = triangle[live]
        inward = shape.inward[here]
        leaving = -np.einsum("tkj,tj->tk", inward, heading[live])
        depth = np.maximum(_dot(inward, place[live][:, None] - shape.place[here]), 0)
        step = np.where(leaving > 1e-9, depth / np.maximum(leaving, 1e-9), np.inf)
        edge = step.argmin(axis=1)
        step = np.take_along_axis(step, edge[:, None], axis=1)[:, 0]
        mate = shape.mate[here * 3 + edge]
        on = (mate >= 0) & (gone[live] + step < reach)
        live, here, edge, step, mate = live[on], here[on], edge[on], step[on], mate[on]
        if not len(live):
            break
        gone[live] += step
        place[live] += heading[live] * step[:, None]
        # Over the edge the part along it stays, the part across turns into the next plane.
        after, before = mate // 3, heading[live]
        ridge = shape.along[here, edge]
        share = np.clip(_dot(before, ridge), -1, 1)[:, None]
        heading[live] = ridge * share + shape.inward[after, mate % 3] * np.sqrt(1 - share * share)
        triangle[live] = after
        sunk[live] += np.minimum(_dot(shape.normal[after], before), 0)
        up = sunk[live] > -SUNK
        live, after = live[up], after[up]
        bend = shape.bend[after]
        flatter = bend < calm[live]
        calm[live[flatter]], normal[live[flatter]] = bend[flatter], shape.normal[after[flatter]]
        level = bend <= half[live]
        ended = live[level & np.isinf(spread[live])]
        spread[ended] = gone[ended]
        walkers.append(live[level])
        crossed.append(after[level])
        # Bent as much once more: a second edge, and what lies between the two is a rim.
        met = ~level & np.isfinite(spread[live])
        second[live[met]] = gone[live[met]]
        live = live[~met]
    walkers, crossed = np.concatenate(walkers), np.concatenate(crossed)
    rim = np.isfinite(second[walkers])
    walkers, crossed = walkers[rim], crossed[rim]
    return calm, normal, spread, (walkers, crossed, second[walkers] - spread[walkers])


def _known(points, triangles, kept):
    """``_shape``, from ``kept`` where that holds the same surface."""
    if not kept or not all(map(np.array_equal, kept["surface"], (points, triangles))):
        kept.update(surface=(points, triangles), shape=_shape(points, triangles))
    return kept["shape"]


def edges(points, triangles, reach, kept=None):
    """What every triangle is to the edges of one ``reach``: (value, lean, side).

    ``value`` (T, 3) is what the edge map shows at least at its corners, and ``lean`` (T,) how far
    its normals turn to ``side`` (T, 3), the normal of the side it lies nearer to. ``points`` are in
    the scene's units. ``kept`` is a dict to hand on from one reach to the next, wider one: how
    the surface bends stays the same and takes seconds to find on a dense mesh.
    """
    points, triangles = np.asarray(points, np.float64), np.asarray(triangles, np.int64)
    kept, count = {} if kept is None else kept, len(triangles)
    value, lean, side = np.zeros((count, 3)), np.zeros(count), np.zeros((count, 3))
    if count > LARGEST or kept.get("dense"):
        return value, lean, side
    shape = _known(points, triangles, kept)
    chosen = np.flatnonzero(shape.bend * reach > LEAST)
    if not len(chosen):
        return value, lean, side
    if len(chosen) > MOST:
        logger.info("Rounded edges are left as baked on %d bent triangles", len(chosen))
        kept.clear()
        kept["dense"] = True  # a wider reach takes in more of them still
        return value, lean, side
    walks = [_walk(shape, chosen, way, reach) for way in (1, -1)]
    (one, first, near, _), (other, second, far, _) = walks
    still = np.maximum(np.minimum(one, other), 0) / shape.bend[chosen]
    turn = np.minimum(np.linalg.norm(first - second, axis=1) / 2, 1)
    much = (
        _smooth(*TURN, turn)
        * (1 - _smooth(*CALM, still))
        * (1 - _smooth(*WIDE, (near + far) / reach))
    )
    # What the bake shows on the crest of a hard edge between two such sides.
    crest = much * np.sqrt(turn**3 * (turn * (6 * turn - 15) + 10))
    toward = np.where((near <= far)[:, None], first, second)
    # A square edge at the border of a rim is hard enough for the bake already.
    alike = _smooth(*SQUARE, _dot(shape.normal[chosen], toward))
    lean[chosen], side[chosen] = much * (1 - _smooth(*APART, turn)) * alike, toward
    # Bent neighbours meet in the middle at the corners they share. A flat side takes no part.
    corners = shape.corners[chosen]
    total, number = (
        np.bincount(corners.ravel(), weights, len(points))
        for weights in (np.repeat(crest, 3), None)
    )
    value[chosen] = (total / np.maximum(number, 1))[corners]
    # A rim between two edges is as close to them as its middle is. A walk may also cut across the
    # corner of a large side, which is no rim for that: what counts is how wide the triangle is.
    for *_, (walkers, crossed, width) in walks:
        width = np.maximum(width, shape.width[crossed]) / reach
        floor = np.zeros(count)
        np.maximum.at(
            floor, crossed, (crest[walkers] - width / (2 * CREST)) * (1 - _smooth(*WIDE, width))
        )
        value = np.maximum(value, floor[:, None])
    return value * value, lean, side


def _faces(mesh):
    """The face of every corner."""
    starts, totals = (np.empty(len(mesh.polygons), np.int32) for _ in range(2))
    mesh.polygons.foreach_get("loop_start", starts)
    mesh.polygons.foreach_get("loop_total", totals)
    face = np.empty(len(mesh.loops), np.int64)
    offset = np.arange(len(face)) - np.repeat(np.cumsum(totals) - totals, totals)
    face[np.repeat(starts, totals) + offset] = np.repeat(np.arange(len(totals)), totals)
    return face


def harden(objects, reach, kept=None):
    """Prepare staged copies for the edge map of one ``reach``: their normals and ``ATTRIBUTE``.

    ``kept`` is a dict that goes along through the reaches of one bake, narrow to wide (``edges``).
    """
    kept = {} if kept is None else kept
    for index, obj in enumerate(objects):
        mesh, world = obj.data, np.array(obj.matrix_world, np.float64)
        mesh.calc_loop_triangles()
        count = len(mesh.loop_triangles)
        if not count:
            continue
        vertices, loops = np.empty((count, 3), np.int32), np.empty((count, 3), np.int32)
        polygon = np.empty(count, np.int32)
        mesh.loop_triangles.foreach_get("vertices", vertices.ravel())
        mesh.loop_triangles.foreach_get("loops", loops.ravel())
        mesh.loop_triangles.foreach_get("polygon_index", polygon)
        if np.linalg.det(world[:3, :3]) < 0:
            # A mirrored object: outside is where its triangles turn the other way round.
            vertices, loops = vertices[:, ::-1], loops[:, ::-1]
        points = np.empty((len(mesh.vertices), 3), np.float32)
        mesh.vertices.foreach_get("co", points.ravel())
        value, lean, side = edges(
            points @ world[:3, :3].T + world[:3, 3], vertices, reach, kept.setdefault(index, {})
        )
        if value.any():
            uses = np.maximum(np.bincount(loops.ravel(), minlength=len(mesh.loops)), 1)
            shown = np.bincount(loops.ravel(), value.ravel(), len(mesh.loops)) / uses
            layer = mesh.attributes.new(ATTRIBUTE, "FLOAT", "CORNER")
            layer.data.foreach_set("value", shown.astype(np.float32))
        if not lean.any():
            continue
        # A face turns as one: its triangles share its corners.
        order = np.argsort(lean, kind="stable")
        most, toward = np.zeros(len(mesh.polygons)), np.zeros((len(mesh.polygons), 3))
        most[polygon[order]] = lean[order]
        toward[polygon[order]] = _unit(side[order] @ world[:3, :3])
        face = _faces(mesh)
        normals = np.empty((len(mesh.loops), 3), np.float32)
        mesh.corner_normals.foreach_get("vector", normals.ravel())
        turned = np.flatnonzero(most[face] > 0)
        share = most[face[turned], None]
        normals[turned] = _unit(normals[turned] * (1 - share) + toward[face[turned]] * share)
        smooth = np.empty(len(mesh.polygons), bool)
        mesh.polygons.foreach_get("use_smooth", smooth)
        mesh.polygons.foreach_set("use_smooth", smooth | (most > 0))
        mesh.normals_split_custom_set(normals)
        mesh.update()
