"""Editable world-space paths. The output is an ordinary surface brush record.

Fit and project the centre line first. Measure one distance along that line, including
across control points. This keeps repeat placement independent of tablet event density.
"""

import json
from math import ceil

import numpy as np

MAX_SAMPLES = 20000
MAX_POINTS = 512
DEFAULTS = dict(
    curve="SMOOTH",
    closed=False,
    pattern="LINE",
    pitch=8.0,
    duty=0.5,
    phase=0.0,
    offset=0.0,
    separation=0.0,
    taper_start=0.0,
    taper_end=0.0,
)
EPS = 1e-8


def controls(points):
    if not 2 <= len(points) <= MAX_POINTS:
        raise ValueError("Use 2 to 512 control points")
    values = np.asarray([list(p) + ([1.0] if len(p) == 3 else []) for p in points], np.float64)
    if (
        values.shape != (len(points), 4)
        or not np.isfinite(values).all()
        or np.abs(values[:, :3]).max() > 1e6
        or values[:, 3].min() < 0
        or values[:, 3].max() > 4
    ):
        raise ValueError("Use finite XYZ control points with optional width from 0 to 4")
    return values


def simplify(samples, radius):
    """Reduce a freehand line by position and radius error, preserving sharp corners."""
    if len(samples) < 2 or len(samples) > MAX_SAMPLES:
        raise ValueError("Choose a continuous stroke with 2 to 20000 samples")
    line = np.column_stack((samples[:, :3], samples[:, 7])).astype(np.float64)
    keep, pending = {0, len(line) - 1}, [(0, len(line) - 1)]
    while pending:
        a, b = pending.pop()
        if b <= a + 1:
            continue
        delta = line[b] - line[a]
        inner = line[a + 1 : b] - line[a]
        t = np.clip((inner @ delta) / max(delta @ delta, 1e-18), 0, 1)
        errors = np.linalg.norm(inner - t[:, None] * delta, axis=1)
        index = int(np.argmax(errors))
        if errors[index] > radius * 0.35:
            mid = a + 1 + index
            keep.add(mid)
            if len(keep) > MAX_POINTS:
                raise ValueError("Too many bends for one path. Select a shorter stroke.")
            pending.extend(((a, mid), (mid, b)))
    line = line[sorted(keep)]
    line[:, 3] /= radius
    return line.tolist()


def fit(points, curve, closed, radius):
    """Piecewise cubic Hermite with chord-length weighted tangents and linear width."""
    if closed and np.linalg.norm(points[-1, :3] - points[0, :3]) < EPS:
        points = points[:-1]
    if len(points) < (3 if closed else 2):
        raise ValueError("A closed path needs three distinct points")
    if closed:
        points = np.vstack((points, points[:1]))
    chords = np.diff(points[:, :3], axis=0)
    lengths = np.linalg.norm(chords, axis=1)
    if np.any(lengths < EPS):
        raise ValueError("Adjacent path points must be distinct")
    steps = np.ceil(lengths / radius).astype(np.int64)
    if steps.sum() > MAX_SAMPLES - 1:
        raise ValueError("Path too long. Increase its radius or split the path.")
    unit = chords / lengths[:, None]
    tangents = np.empty_like(points[:, :3])
    tangents[0], tangents[-1] = unit[0], unit[-1]
    tangents[1:-1] = (unit[1:] + unit[:-1]) / 2
    if closed:
        tangents[0] = tangents[-1] = (unit[0] + unit[-1]) / 2
    pieces = [points[:1]]
    for i, count in enumerate(steps):
        t = (np.arange(1, count + 1) / count)[:, None]
        seg = points[i] + t * (points[i + 1] - points[i])
        if curve == "SMOOTH":
            # Bound both handles by the shorter neighbouring chord, to avoid long
            # loops next to closely spaced points.
            left = lengths[i - 1] if i or closed else lengths[i]
            right = (
                lengths[(i + 1) % len(lengths)] if i + 1 < len(lengths) or closed else lengths[i]
            )
            m0 = tangents[i] * min(left, lengths[i])
            m1 = tangents[i + 1] * min(right, lengths[i])
            seg[:, :3] += t * (1 - t) * ((1 - t) * (m0 - chords[i]) - t * (m1 - chords[i]))
        pieces.append(seg)
    return np.concatenate(pieces)


def project(points, nearest, radius):
    xyz, normals, faces = [], [], []
    for p in points:
        hit = nearest(tuple(p))
        if hit is None or hit[3] > radius * 3:
            raise ValueError(
                f"Path leaves the surface near {np.round(p, 4).tolist()}. Add a control point."
            )
        xyz.append(tuple(hit[0]))
        normals.append(tuple(hit[1]))
        faces.append(hit[2])
    return np.asarray(xyz), np.asarray(normals), np.asarray(faces)


def distances(length, radius, options, limit):
    """Fit an integer number of periods to a closed loop. Never double-stamp its seam."""
    closed = options["closed"]
    pattern = options["pattern"]
    pitch = radius * options["pitch"]
    if closed:
        pitch = length / max(1, round(length / pitch))
    step = radius * 0.32
    if pattern == "DOTS":
        start = pitch * options["phase"] % pitch
        if length / pitch > limit:
            raise ValueError("Too many repeats. Increase the pitch.")
        result = np.arange(start, length if closed else length + EPS, pitch)
        return result[result < length - EPS] if closed else result
    if length / step > limit:
        raise ValueError("Too many brush samples. Increase the radius or split the path.")
    if pattern == "LINE":
        return np.linspace(0, length, ceil(length / step) + 1)[: (-1 if closed else None)]
    # Duty measures the length between dab centres. Rounded caps extend one radius.
    chunks = []
    for i in range(-1, ceil(length / pitch) + 1):
        start = (i + options["phase"]) * pitch
        end = min(length, start + pitch * options["duty"])
        start = max(0.0, start)
        if end - start > EPS:
            chunks.append(np.linspace(start, end, ceil((end - start) / step) + 1))
    result = np.concatenate(chunks) if chunks else np.empty(0)
    return result[result < length - EPS] if closed else result


def options(settings):
    opts = {**DEFAULTS, **settings}
    if set(opts) != set(DEFAULTS) or type(opts["closed"]) is not bool:
        raise ValueError("Invalid path settings")
    if opts["curve"] not in ("LINEAR", "SMOOTH") or opts["pattern"] not in (
        "LINE",
        "DASHES",
        "DOTS",
    ):
        raise ValueError("Unknown curve or path pattern")
    for key, lo, hi in (
        ("pitch", 2, 256),
        ("phase", 0, 1),
        ("duty", 0.01, 1),
        ("offset", -64, 64),
        ("separation", 0, 128),
        ("taper_start", 0, 1),
        ("taper_end", 0, 1),
    ):
        if type(opts[key]) not in (int, float) or not lo <= opts[key] <= hi:
            raise ValueError(f"{key} must be between {lo} and {hi}")
    return opts


def decode(payload):
    """Validate editable data on import before Blender allocates any records."""
    try:
        if type(payload) is not str or len(payload) > 131072:
            raise ValueError()
        values = json.loads(payload)
        if not isinstance(values, dict) or not isinstance(values.get("points"), list):
            raise ValueError()
        points = values.pop("points")
        if not all(isinstance(p, list) and all(type(x) in (int, float) for x in p) for p in points):
            raise ValueError()
        controls(points)
        return dict(points=points, **options(values))
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ValueError("Invalid surface path data") from None


def build(points, radius, nearest, **settings):
    """Return sample rows, polygon anchors and the projected centre-line length."""
    opts = options(settings)
    if not 0.0001 <= radius <= 10:
        raise ValueError("Choose a radius between 0.0001 and 10")
    line = fit(controls(points), opts["curve"], opts["closed"], radius)
    xyz, _, _ = project(line[:, :3], nearest, radius)
    steps = np.linalg.norm(np.diff(xyz, axis=0), axis=1)
    if np.any(steps > 3 * radius):
        raise ValueError("Path jumps between surfaces. Add control points or split the path.")
    keep = np.r_[True, steps > EPS]
    xyz, widths = xyz[keep], line[keep, 3]
    s = np.r_[0.0, steps[steps > EPS].cumsum()]
    length = float(s[-1])
    if length < EPS:
        raise ValueError("Path collapses to a single surface point")
    offsets = [opts["offset"]]
    if opts["separation"]:
        offsets = [opts["offset"] + sign * opts["separation"] / 2 for sign in (-1, 1)]
    at = distances(length, radius, opts, MAX_SAMPLES // len(offsets))
    if len(at) * len(offsets) > MAX_SAMPLES:
        raise ValueError("Too many samples. Increase the radius or split the path.")
    width = np.interp(at, s, widths)
    if not opts["closed"]:
        for key, d in (("taper_start", at), ("taper_end", length - at)):
            if opts[key]:
                u = np.clip(d / (length * opts[key]), 0, 1)
                width *= u * u * (3 - 2 * u)
    at, width = at[width > EPS], width[width > EPS]
    if not len(at):
        raise ValueError("No visible samples. Check width, pitch, phase and taper.")

    def positions(d):
        if opts["closed"]:
            d = d % length
        return np.column_stack([np.interp(d, s, axis) for axis in xyz.T])

    def unit(v):
        norm = np.linalg.norm(v, axis=1, keepdims=True)
        if np.any(norm < EPS):
            raise ValueError("Undefined tangent. Remove reversals or split the path.")
        return v / norm

    centres, normals, polygons = project(positions(at), nearest, radius)
    delta = min(radius * 0.35, length * 0.1)
    directions = positions(at + delta) - positions(at - delta)
    side = unit(np.cross(normals, directions))
    samples, anchors = [], []
    for offset in offsets:
        pos, up, faces = centres, normals, polygons
        if offset:
            pos, up, faces = project(centres + side * (offset * radius), nearest, radius)
        tangents = unit(np.cross(np.cross(up, directions), up))
        samples.append(
            np.column_stack(
                (pos, up, np.ones(len(at)), radius * width, np.zeros((len(at), 2)), tangents)
            )
        )
        anchors.append(np.column_stack((pos, faces)))
    return (
        np.concatenate(samples).astype(np.float32),
        np.concatenate(anchors).astype(np.float32),
        length,
    )


def data(points, settings):
    return json.dumps(
        dict(points=points, **{k: settings.get(k, v) for k, v in DEFAULTS.items()}),
        separators=(",", ":"),
        allow_nan=False,
    )


def rebuild(stroke, ts, definition, radius):
    """Resolve every point before editing the stored stroke. Touch its cache once."""
    from ..core import layer_stack
    from . import stroke_raster, strokes, surface_reach

    samples, anchors, length = build(radius=radius, nearest=surface(ts), **definition)
    payload = data(definition["points"], definition)
    with layer_stack.replay(ts):
        stroke.radius = radius
        stroke.path_data = payload
        stroke.samples = stroke_raster.pack_samples(samples)
        stroke.anchors = surface_reach.pack_anchors(anchors)
        stroke.sample_count = len(samples)
        stroke.bounds_min, stroke.bounds_max = stroke_raster.bounds(samples)
        stroke.reach, stroke.projection = "SURFACE", "SURFACE"
    strokes.touch(ts.id_data.open_painter, stroke)
    return length


class Surface:
    """Nearest-surface lookup over the evaluated meshes of a set.

    ``found`` keeps the mesh and the face of every answer, and ``labels`` each mesh's face flags
    whose name starts with ``prefix``, so a caller can tell on which parts its points landed.
    """

    def __init__(self, ts, prefix=None):
        from mathutils.bvhtree import BVHTree

        from ..geometry.snapshots import targets

        self.trees, self.labels, self.found = [], [], []
        with targets(ts) as found:
            for target in found:
                triangles = target["tri_vertices"]
                tree = BVHTree.FromPolygons(target["positions"].tolist(), triangles.tolist())
                self.trees.append((tree, target["tri_polygons"].copy()))
                self.labels.append(self._flags(target["mesh"], prefix) if prefix else {})

    @staticmethod
    def _flags(mesh, prefix):
        flags = {}
        for attribute in mesh.attributes:
            kind = attribute.domain, attribute.data_type
            if attribute.name.startswith(prefix) and kind == ("FACE", "BOOLEAN"):
                values = np.empty(len(mesh.polygons), bool)
                attribute.data.foreach_get("value", values)
                flags[attribute.name] = values
        return flags

    def __call__(self, point):
        best = None
        for mesh, (tree, polygons) in enumerate(self.trees):
            at, normal, index, distance = tree.find_nearest(point)
            if at is not None and (best is None or distance < best[3]):
                best, where = (at, normal, int(polygons[index]), distance), mesh
        if best is not None:
            self.found.append((where, best[2]))
        return best


def surface(ts, prefix=None):
    return Surface(ts, prefix)
