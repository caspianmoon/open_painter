"""Deterministic, vectorized grayscale sources in texture coordinates.

All sources share ``evaluate(kind, u, v, seed=1, scale=8, **params)``. Coordinates
are broadcastable arrays, not pixel indices. ``angle`` is in degrees; ``width``
and ``density`` are dimensionless. No image-dependent normalization is used.
The Perlin implementation uses quintic interpolation of lattice gradients:
https://mrl.cs.nyu.edu/~perlin/noise/ . The integer hash and 2D implementations
here are original and do not use the reference permutation table.
"""

from ..evaluation.metrics import measured

import numpy as np


NOISES = {
    "PERLIN": "Quintic-interpolated two-dimensional gradient noise",
    "SIMPLEX": "Two-dimensional simplex lattice gradient noise",
    "FBM": "Normalized octave sum of gradient noise",
    "VALUE": "Quintic-interpolated random lattice values",
    "VORONOI": "Stable random grayscale per nearest feature cell",
    "CELLULAR": "Rounded cell interiors from feature distances",
    "WORLEY": "Distance to the nearest jittered feature point",
    "CLOUD": "Soft low-frequency octave noise",
    "FRACTAL": "Fine six-octave gradient fractal",
    "MULTI_FRACTAL": "Multiplicative octave modulation",
    "RIDGED": "Sharp ridges from folded gradient noise",
    "TURBULENCE": "Absolute-value gradient octave sum",
    "DIRECTIONAL": "Stretched gradient noise along one axis",
    "ANISOTROPIC": "Fine, strongly stretched octave noise",
    "WARPED": "Gradient noise with continuous domain distortion",
    "GRUNGE_FINE": "Small-scale uneven surface variation",
    "GRUNGE_MEDIUM": "Multiscale stained surface variation",
    "WEATHERING_FRONT": "Irregular damage growth with coarse islands and fine broken boundaries",
    "CORROSION_GRAIN": "Fine oxide granules and pits without broad surface swelling",
    "RUNOFF_TRAILS": "Finite downward trails with varied length and taper",
    "GRUNGE_HEAVY": "High-contrast clustered surface variation",
    "GRUNGE_SPOTS": "Irregular spots with soft breakup",
    "GRUNGE_SCRATCHES": "Short straight sticks of one width, one to a cell",
    "GRUNGE_STREAKS": "Broken directional streaks",
    "GRUNGE_DIRT": "Clouded grime with fine variation",
    "GRUNGE_DUST": "Sparse fine particulate coverage",
    "GRUNGE_LEAKS": "Uneven elongated drip coverage",
    "GRUNGE_CRACKS": "Warped cellular boundaries",
    "METAL_GRAIN": "Fine metallic microstructure",
    "BRUSHED_METAL_LINES": "Directional fine brushing and scratches",
    "MACHINING_LINES": "Concentric machining grooves with variation",
    "CASTING_NOISE": "Porous casting pits and coarse texture",
    "ORANGE_PEEL": "Rounded micro-dimples for coated surfaces",
    "PLASTIC_GRAIN": "Fine rounded molded surface grain",
    "RUBBER_GRAIN": "Matte granular irregularity",
    "LEATHER_GRAIN": "Warped cell creases with fine grain",
    "FABRIC_WEAVE": "Alternating raised warp and weft threads",
    "WOOD_GRAIN": "Warped growth rings along the grain",
    "WOOD_PORES": "Fine elongated timber pores",
    "CONCRETE_PORES": "Sparse rounded concrete pits",
    "CONCRETE_AGGREGATE": "Multiscale mineral aggregate cells",
    "STONE_GRAIN": "Contrasting mineral flecks at multiple scales",
    "RUST_FLAKES": "Layered irregular corrosion flakes",
    "RUST_PITTING": "Clustered surface corrosion pits",
    "OXIDATION_SPOTS": "Soft clustered oxidation patches",
    "HAMMERED_METAL": "Rounded overlapping hammer impressions",
    "SAND_GRAIN": "Fine uneven mineral grains",
    "DUST_SPECKLES": "Sparse separated dust particles",
}

FILLS = {
    "SOLID": "Constant grayscale value",
    "GRADIENT": "Repeating linear gradient",
    "LINEAR_GRADIENT": "Repeating linear gradient along the rotated axis",
    "RADIAL_GRADIENT": "Radial falloff around a configurable center",
    "PATTERN": "Rounded tiled geometric pattern",
    "TILE_PATTERN": "Square tiles with configurable grout",
    "BRICK_PATTERN": "Staggered bricks with configurable grout",
    "HEX_PATTERN": "Hexagonal cells with configurable borders",
    "GRID": "Orthogonal grid lines",
    "CHECKER": "Alternating checker squares",
    "STRIPES": "Parallel bands with configurable width",
    "DOTS": "Regular round dots",
    "SCRATCHES": "Short straight sticks of one width, one to a cell. Fine Scratches looks like handling",
    "DIRECTIONAL_SCRATCHES": "Short parallel sticks of one width. Drag Scratches looks like dragging",
    "CRACKS": "Cell-boundary fracture lines",
    "FIBERS": "Uneven elongated directional fibers",
    "FINGERPRINTS": "Warped nested fingerprint ridges in sparse elliptical patches",
    "SWIRLS": "Broken circular microscratches around seeded polishing centers",
    "SMUDGES": "Soft uneven stretched handling marks",
    "VEINS": "Warped branching mineral veins at several scales",
    "TAPERED_SCRATCHES": "Sparse curved abrasion with pressure-tapered ends and variable depth",
    "FINE_SCRATCHES": "Long hairline scratches in loose bundles that cross, most of them faint and a few deep",
    "DRAG_SCRATCHES": "Long hairline scratches from dragging one way, most of them faint and a few deep",
    "FINE_FISSURES": "Open branching surface fissures with tapered tips, without cell outlines",
    "FRACTURED_PAINT": "Sharp irregular paint fragments with chipped boundaries and varied sizes",
}

CATALOG = {**NOISES, **FILLS}
ALIASES = {
    "PERLIN_NOISE": "PERLIN", "SIMPLEX_NOISE": "SIMPLEX", "FBM_NOISE": "FBM",
    "VALUE_NOISE": "VALUE", "CELLULAR_NOISE": "CELLULAR", "WORLEY_NOISE": "WORLEY",
    "CLOUD_NOISE": "CLOUD", "FRACTAL_NOISE": "FRACTAL", "MULTI_FRACTAL_NOISE": "MULTI_FRACTAL",
    "RIDGED_NOISE": "RIDGED", "DIRECTIONAL_NOISE": "DIRECTIONAL",
    "ANISOTROPIC_NOISE": "ANISOTROPIC", "WARPED_NOISE": "WARPED",
    "GRUNGE": "GRUNGE_MEDIUM", "NOISE": "FBM", "PROCEDURAL_NOISE": "FBM",
    "SOLID_COLOR": "SOLID", "WEAVE": "FABRIC_WEAVE", "PITS": "CONCRETE_PORES",
    "SPOTS": "GRUNGE_SPOTS", "STREAKS": "GRUNGE_STREAKS", "CRACKING": "CRACKS",
    "RANDOM_SCRATCHES": "SCRATCHES", "BRUSHED": "BRUSHED_METAL_LINES",
    "MACHINING": "MACHINING_LINES",
}
# The texels one cell needs before a pattern's marks are about a texel wide. Thinner ones are
# caught by one texel and missed by the next: scratches, pores and creases fall apart into dots.
# Patterns not listed here are noise, which reads as grain from two texels a cell. The ``FILTERED``
# ones never fall apart: under the number given here their lines run together into a haze.
MARK_TEXELS = {
    "RUST_FLAKES": 10, "FABRIC_WEAVE": 7, "DUST_SPECKLES": 6, "GRUNGE_DUST": 6, "WOOD_PORES": 11,
    "GRID": 12, "TILE_PATTERN": 12, "BRICK_PATTERN": 12, "HEX_PATTERN": 12,
    "SCRATCHES": 12, "GRUNGE_SCRATCHES": 12, "DIRECTIONAL_SCRATCHES": 14, "VEINS": 22,
    "CRACKS": 28, "GRUNGE_CRACKS": 28, "LEATHER_GRAIN": 28, "TAPERED_SCRATCHES": 30,
    "SWIRLS": 36, "FINE_FISSURES": 36, "RUNOFF_TRAILS": 36,
    "FINE_SCRATCHES": 14, "DRAG_SCRATCHES": 14, "FINGERPRINTS": 56,
}


# Patterns that draw a mark thinner than a texel as a fainter one, so they need the texel's size.
FILTERED = frozenset({"FINE_SCRATCHES", "DRAG_SCRATCHES"})
# How far from its middle such a mark reaches at least, in texels. At 1 its brightness swings by half
# between the middle of a texel and the border of two, and a line that crosses them slowly is a row
# of dashes.
DRAWN_TEXELS = 1.4


def filtered(kind):
    """Whether a source, named as ``evaluate`` takes it, is drawn for the texel."""
    key = str(kind).strip().upper().replace("-", "_").replace(" ", "_")
    return ALIASES.get(key, key) in FILTERED


def texels_per_cell(kind, black=0.0):
    """How many texels one cell of a pattern needs before a texture can show its marks.

    A ``FILTERED`` mark thinner than a texel is fainter by as much, about 0.018 for each texel of
    a cell. A mask that cuts the faint ones away at ``black`` leaves something only of wider ones.
    """
    return MARK_TEXELS.get(kind, 2) + (55 * float(black) if kind in FILTERED else 0)


_HASH_SCALE = np.float32(1.0 / 4294967296.0)
_recent_lattice = []  # [(array, uint32 conversion)] of the last few coordinate arrays


def _to_lattice(values):
    """Lattice coordinate array as uint32 (modulo 2**32).

    Noise primitives hash the same coordinate arrays several times with
    different seeds; the last few conversions are kept by array identity (the
    cache holds the arrays alive, so an id cannot be recycled underneath it)
    until the enclosing evaluate() call returns.
    """
    if isinstance(values, np.ndarray) and values.ndim:
        for source, converted in _recent_lattice:
            if source is values:
                return converted
    with np.errstate(invalid="ignore"):
        converted = np.asarray(values, dtype=np.int64).astype(np.uint32)
    if isinstance(values, np.ndarray) and values.ndim:
        _recent_lattice.append((values, converted))
        del _recent_lattice[:-6]
    return converted


def _hash_lattice(a, b, seed):
    """Hash of uint32 lattice coordinates; two scratch buffers, no temporaries beyond them."""
    with np.errstate(over="ignore"):
        salt = np.uint32(((int(seed) & 0xFFFFFFFF) * 2246822519) & 0xFFFFFFFF)
        if np.ndim(a) == 0 or np.ndim(b) == 0:
            h = a * np.uint32(374761393) + b * np.uint32(668265263) + salt
            h = (h ^ (h >> np.uint32(13))) * np.uint32(1274126177)
            h ^= h >> np.uint32(16)
            return np.float32(h) * _HASH_SCALE
        if a.shape != b.shape:
            a, b = np.broadcast_arrays(a, b)
        h = a * np.uint32(374761393)
        t = b * np.uint32(668265263)
        h += t
        h += salt
        np.right_shift(h, np.uint32(13), out=t)
        t ^= h
        np.multiply(t, np.uint32(1274126177), out=h)
        np.right_shift(h, np.uint32(16), out=t)
        h ^= t
    result = h.astype(np.float32)
    result *= _HASH_SCALE
    return result


def _hash(x, y, seed):
    # Unsigned 32-bit arithmetic implements the intended modulo-2**32 hash
    # directly; uint64 intermediates and masks doubled all lattice temporaries.
    return _hash_lattice(_to_lattice(x), _to_lattice(y), seed)


def _reverse_subtract(value, target):
    """target = value - target in place when that keeps NumPy's promotion."""
    if isinstance(target, np.ndarray) and target.ndim and np.result_type(value, target) == target.dtype:
        return np.subtract(value, target, out=target)
    return value - target


def _inplace(operation, target, other):
    """target = operation(target, other) in place when that keeps NumPy's promotion."""
    if isinstance(target, np.ndarray) and target.ndim and np.result_type(target, other) == target.dtype:
        return operation(target, other, out=target)
    return operation(target, other)


def _fade(t):
    # t * t * t * (t * (t * 6 - 15) + 10), evaluated in that order, reusing buffers
    inner = t * 6
    inner = _inplace(np.subtract, inner, 15)
    inner = _inplace(np.multiply, inner, t)
    inner = _inplace(np.add, inner, 10)
    cubic = t * t
    cubic = _inplace(np.multiply, cubic, t)
    return _inplace(np.multiply, cubic, inner)


def _mix(a, b, t):
    # a + (b - a) * t
    delta = b - a
    delta = _inplace(np.multiply, delta, t)
    return _inplace(np.add, delta, a)


def _smooth(a, b, x):
    t = np.clip((x - a) / max(float(b - a), 1e-6), 0, 1)
    return t * t * (3 - 2 * t)


def _value(x, y, seed):
    ix, iy = np.floor(x), np.floor(y)
    tx, ty = _fade(x - ix), _fade(y - iy)
    return _mix(_mix(_hash(ix, iy, seed), _hash(ix + 1, iy, seed), tx),
                _mix(_hash(ix, iy + 1, seed), _hash(ix + 1, iy + 1, seed), tx), ty)


def _gradient(ix, iy, dx, dy, seed):
    angle = _hash(ix, iy, seed)
    angle *= np.float32(2 * np.pi)
    return _gradient_angle(angle, dx, dy)


def _gradient_angle(angle, dx, dy):
    # cos(angle) * dx + sin(angle) * dy, reusing the angle buffer
    if np.ndim(angle) == 0:
        return np.cos(angle) * dx + np.sin(angle) * dy
    along = _inplace(np.multiply, np.cos(angle), dx)
    across = _inplace(np.multiply, np.sin(angle, out=angle), dy)
    return _inplace(np.add, along, across)


def _perlin(x, y, seed):
    ix, iy = np.floor(x), np.floor(y)
    dx, dy = x - ix, y - iy
    ix1, iy1 = ix + 1, iy + 1
    fade_x, fade_y = _fade(dx), _fade(dy)
    return _mix(_mix(_gradient(ix, iy, dx, dy, seed),
                     _gradient(ix1, iy, dx - 1, dy, seed), fade_x),
                _mix(_gradient(ix, iy1, dx, dy - 1, seed),
                     _gradient(ix1, iy1, dx - 1, dy - 1, seed), fade_x), fade_y)


def _hash3(a, b, c, seed):
    """Hash of three uint32 lattice coordinates."""
    with np.errstate(over="ignore"):
        h = a * np.uint32(374761393) + b * np.uint32(668265263) + c * np.uint32(3266489917)
        h = h + np.uint32(((int(seed) & 0xFFFFFFFF) * 2246822519) & 0xFFFFFFFF)
        h = (h ^ (h >> np.uint32(13))) * np.uint32(1274126177)
        return h ^ (h >> np.uint32(16))


def _perlin3(x, y, z, seed):
    """Gradient noise in space: the same on both sides of a UV seam or a sharp edge."""
    corner = [np.floor(axis) for axis in (x, y, z)]
    dx, dy, dz = x - corner[0], y - corner[1], z - corner[2]
    with np.errstate(invalid="ignore"):
        ix, iy, iz = (axis.astype(np.int64).astype(np.uint32) for axis in corner)

    def lean(i, j, k):
        h = _hash3(ix + np.uint32(i), iy + np.uint32(j), iz + np.uint32(k), seed) >> np.uint32(28)
        px, py, pz = dx - i, dy - j, dz - k
        # One of the twelve directions to the middle of a cube's edge.
        first = np.where(h < 8, px, py)
        second = np.where(h < 4, py, np.where((h == 12) | (h == 14), px, pz))
        return np.where(h & 1, -first, first) + np.where(h & 2, -second, second)

    fade_x, fade_y, fade_z = _fade(dx), _fade(dy), _fade(dz)
    planes = [_mix(_mix(lean(0, 0, k), lean(1, 0, k), fade_x),
                   _mix(lean(0, 1, k), lean(1, 1, k), fade_x), fade_y) for k in (0, 1)]
    return _mix(planes[0], planes[1], fade_z)


def _shards3(x, y, z, seed):
    """A random number for each of the irregular polygons, about a cell wide, that fill space."""
    corner = [np.floor(axis - np.float32(0.5)) for axis in (x, y, z)]
    dx, dy, dz = x - corner[0], y - corner[1], z - corner[2]
    with np.errstate(invalid="ignore"):
        ix, iy, iz = (axis.astype(np.int64).astype(np.uint32) for axis in corner)
    nearest, winner = np.full(np.shape(x), 9, np.float32), np.zeros(np.shape(x), np.uint32)
    for i, j, k in np.ndindex(2, 2, 2):
        h = _hash3(ix + np.uint32(i), iy + np.uint32(j), iz + np.uint32(k), seed)
        # Its middle lies a fifth to four fifths into the cell: a cell further off is not nearer.
        px, py, pz = ((h >> np.uint32(shift) & np.uint32(1023)).astype(np.float32) * np.float32(0.6 / 1023)
                      + np.float32(0.2) for shift in (0, 10, 20))
        away = (dx - i - px) ** 2 + (dy - j - py) ** 2 + (dz - k - pz) ** 2
        closer = away < nearest
        nearest, winner = np.where(closer, away, nearest), np.where(closer, h, winner)
    with np.errstate(over="ignore"):
        h = winner * np.uint32(2654435769)
        h = (h ^ (h >> np.uint32(15))) * np.uint32(2246822519)
        h = h ^ (h >> np.uint32(13))
    return (h >> np.uint32(8)).astype(np.float32) * np.float32(2 ** -24)


def wear_noise(x, y, z, seed):
    """Zones that are handled or left alone, and noise one, a half and a quarter of a cell wide."""
    x, y, z = (np.asarray(axis, np.float32) for axis in (x, y, z))
    zones = 0.68 * _perlin3(x * 0.13, y * 0.13, z * 0.13, seed + 1)
    zones += 0.32 * _perlin3(x * 0.29 + 5.3, y * 0.29 - 2.1, z * 0.29 + 9.7, seed + 2)
    return (zones, _perlin3(x, y, z, seed + 3),
            _perlin3(x * 2.03 + 13.1, y * 2.03 - 7.7, z * 2.03 + 3.9, seed + 4),
            _perlin3(x * 4.1 - 6.3, y * 4.1 + 17.3, z * 4.1 - 11.9, seed + 5))


def wear_breakup(x, y, z, seed, noise=None):
    """How much a place on a model is rubbed: about evenly spread over 0 to 1, without a hard border.

    Hands and holsters do not nibble: it varies from stretch to stretch, several cells long. It is
    read at the position on the model, so it continues around the edge it sits on.
    """
    zones, one, two, four = noise or wear_noise(x, y, z, seed)
    return _smooth(-0.33, 0.33, 0.75 * zones + 0.16 * one + 0.07 * two + 0.04 * four)


def wear_flakes(x, y, z, seed, noise=None):
    """How easily a coat breaks off at a place on a model: about evenly spread over 0 to 1.

    It breaks in flakes, a cell and a third of a cell wide, whose outlines are torn: the same
    noise that says where a model is handled pushes the polygons they are cut from about.
    """
    zones, one, two, four = noise or wear_noise(x, y, z, seed)
    a = x + 0.6 * (one + 0.3 * four)
    b = y + 0.6 * (0.8 * two - 0.3 * four)
    c = z + 0.6 * (0.7 * (two - one) + 0.3 * four)
    large = _shards3(a * 0.8, b * 0.8, c * 0.8, seed + 7)
    small = _shards3(a * 2.6 + 5.7, b * 2.6 + 1.3, c * 2.6 - 4.9, seed + 8)
    return _smooth(-0.45, 0.45, 0.62 * zones + 0.42 * (large - 0.5) + 0.30 * (small - 0.5) + 0.20 * four)


def _simplex(x, y, seed):
    skew, unskew = np.float32(0.3660254037844386), np.float32(0.21132486540518713)
    s = (x + y) * skew
    ix, iy = np.floor(x + s), np.floor(y + s)
    t = (ix + iy) * unskew
    dx, dy = x - ix + t, y - iy + t
    ox = (dx > dy).astype(np.float32)
    oy = 1 - ox
    result = np.zeros_like(x)
    for cx, cy, px, py in ((ix, iy, dx, dy),
                           (ix + ox, iy + oy, dx - ox + unskew, dy - oy + unskew),
                           (ix + 1, iy + 1, dx - 1 + 2 * unskew, dy - 1 + 2 * unskew)):
        attenuation = np.maximum(0.5 - px * px - py * py, 0)
        result += attenuation ** 4 * _gradient(cx, cy, px, py, seed)
    return result * 70


def _fbm(x, y, seed, octaves=4, persistence=0.5, mode="FBM"):
    result, total, amplitude = np.zeros_like(x), 0.0, 1.0
    for i in range(min(max(int(octaves), 1), 8)):
        n = _perlin(x, y, seed + i * 53)
        if mode == "RIDGED":
            n = (1 - np.abs(n) * 1.8) ** 2
        elif mode == "TURBULENCE":
            n = np.abs(n) * 1.8
        else:
            n = 0.5 + n * 0.8
        result += amplitude * n
        total += amplitude
        amplitude *= np.clip(persistence, 0.05, 0.95)
        x, y = x * 2.03 + 13.1, y * 2.03 - 7.7
    return result / total


def _cells(x, y, seed, *, need_first=True, need_second=True, need_identity=True):
    """Requested nearest/second distances and cell value, or None when unused.

    Keep the full 5x5 search and strict winner ordering, including distance ties.
    Most sources only consume one output. Hash the winning cell's identity once
    instead of hashing identities for all 25 candidates that will be discarded.
    The default three-output API remains available to existing callers.
    """
    ix, iy = np.floor(x), np.floor(y)
    first = np.full_like(x, np.inf)
    second = first.copy() if need_second else None
    if need_identity:
        winner_x, winner_y = np.zeros_like(ix), np.zeros_like(iy)
        selected = np.zeros_like(first, dtype=bool)
    for dy in range(-2, 3):
        cy = iy + dy
        for dx in range(-2, 3):
            cx = ix + dx
            # px = cx + hash; dist = (x - px) ** 2 + (y - py) ** 2, reusing buffers
            px = _reverse_subtract(x, _inplace(np.add, _hash(cx, cy, seed), cx))
            px = _inplace(np.multiply, px, px)
            py = _reverse_subtract(y, _inplace(np.add, _hash(cx, cy, seed + 79), cy))
            py = _inplace(np.multiply, py, py)
            dist = px + py
            if need_second or need_identity:
                closer = dist < first
            if need_second:
                second = np.where(closer, first, np.minimum(second, dist))
            if need_identity:
                winner_x = np.where(closer, cx, winner_x)
                winner_y = np.where(closer, cy, winner_y)
                selected = np.logical_or(selected, closer)
            first = np.minimum(first, dist)
    identity = (np.where(selected, _hash(winner_x, winner_y, seed + 173),
                         np.zeros_like(x)) if need_identity else None)
    return (np.sqrt(first) if need_first else None,
            np.sqrt(second) if need_second else None, identity)


def _scratch(x, y, seed, width=0.025, density=0.55, directional=False):
    # One finite segment per jittered cell, evaluated with neighbors. This avoids
    # full-image line generation and is independent of texture tile boundaries.
    ix, iy = np.floor(x), np.floor(y)
    result = np.zeros_like(x)
    for dy in range(-1, 2):
        cy = iy + dy
        for dx in range(-1, 2):
            cx = ix + dx
            px = x - cx - _hash(cx, cy, seed)
            py = y - cy - _hash(cx, cy, seed + 21)
            angle = (_hash(cx, cy, seed + 51) - 0.5) * (0.16 if directional else np.pi)
            sin, cos = np.sin(angle), np.cos(angle)
            along = px * sin + py * cos
            across = px * cos - py * sin
            half = 0.12 + _hash(cx, cy, seed + 62) * 0.55
            distance = np.sqrt(across ** 2 + np.maximum(np.abs(along) - half, 0) ** 2)
            line = 1 - _smooth(width * 0.25, width, distance)
            result = np.maximum(result, line * (_hash(cx, cy, seed + 9) < density))
    return result


def _pores(x, y, seed, radius=0.2, density=0.55):
    f1, _, identity = _cells(x, y, seed, need_second=False)
    return (1 - _smooth(radius * 0.3, radius, f1)) * (identity < density)


def _tapered_trace(along, across, half_length, width, bend):
    """A finite pressure trace. Both width and opacity vanish at the tips.

    Unlike the legacy capsule-distance scratch, a pressure trace has no circular
    cap and no constant-width bright center running into an abrupt endpoint.
    Coordinates/parameters are per-cell fields, so strip evaluation stays exact.
    """
    t = along / np.maximum(half_length, np.float32(1e-5))
    pressure = np.maximum(1 - t * t, 0)
    center = bend * (t * t - 0.35) * half_length
    relative = np.abs(across - center) / np.maximum(width * pressure, np.float32(1e-6))
    line = 1 - _smooth(0.15, 1, relative)
    return line * np.sqrt(pressure)


def _tapered_scratches(x, y, seed, width=0.024, density=0.34):
    """Seeded finite abrasion, with varied curvature, length and pressure."""
    ix, iy = np.floor(x), np.floor(y)
    result = np.zeros_like(x)
    for dy in range(-1, 2):
        for dx in range(-1, 2):
            cx, cy = ix + dx, iy + dy
            px = x - cx - _hash(cx, cy, seed)
            py = y - cy - _hash(cx, cy, seed + 21)
            angle = (_hash(cx, cy, seed + 51) - 0.5) * np.float32(np.pi)
            along = px * np.sin(angle) + py * np.cos(angle)
            across = px * np.cos(angle) - py * np.sin(angle)
            half_length = 0.10 + _hash(cx, cy, seed + 62) ** 2 * 0.55
            local_width = width * (0.25 + _hash(cx, cy, seed + 73) * 0.75)
            bend = (_hash(cx, cy, seed + 87) - 0.5) * 0.17
            trace = _tapered_trace(along, across, half_length, local_width, bend)
            # A groove's depth changes with pressure and with the surface. The
            # low-frequency modulation cannot create disconnected white dashes.
            trace *= 0.35 + _hash(cx, cy, seed + 99) * 0.65
            result = np.maximum(result, trace * (_hash(cx, cy, seed + 9) < density))
    return result


def _hairlines(x, y, seed, crossing=True, texel=0.0):
    """Long scratches in lanes: nine sets of lanes, each lane cut into slots with one scratch.

    A scratch stays in its own lane and slot, so a texel looks at one per set instead of at its
    neighbours, and it may be several cells long. Real ones come in bundles, dig in quickly and
    lift off slowly, keep their width, and most of them hardly mark the surface: depth falls off
    steeply. What digs in deep soon stops, so the longest are faint. Long deep ones look drawn,
    and give away that the pattern runs on from one part of a model to the next.

    ``texel`` is the width of a texel in cells, or one for each of ``x``. A scratch thinner than
    that is drawn as wide as a texel and fainter by as much, which is what a texel sees of it: read
    at one point of each texel it would fall apart into dots.
    """
    result = np.zeros(np.shape(x), np.asarray(x).dtype)   # in row order whatever the input's is
    marks = result.reshape(-1)
    least = np.maximum(np.float32(DRAWN_TEXELS) * np.asarray(texel, np.float32), np.float32(1e-5))
    # Nothing drags perfectly straight, and what drags together bends together. A little: bent
    # more, scratches look like hairs.
    px = x + _perlin(x * 0.13, y * 0.13, seed + 5) * 0.3 + _perlin(x * 0.7, y * 0.7, seed + 6) * 0.03
    py = y + _perlin(x * 0.13, y * 0.13, seed + 7) * 0.3 + _perlin(x * 0.7, y * 0.7, seed + 8) * 0.03
    for k in range(9):
        lean = float(_hash(np.float32(k), np.float32(3), seed + 2)) - 0.5
        # Along v, more or less: closer together they look combed. Unless all drag one way, three
        # sets cross the others, each in its own sixth of a turn: left to chance they meet at
        # right angles, which looks like a grid.
        angle = np.float32(lean * (1.7 if k % 3 else 1.0) + (0.0 if k % 3 else (k // 3 - 1) * 1.05)
                           if crossing else lean * 0.16)
        cos, sin = np.cos(angle), np.sin(angle)
        along, across = py * cos + px * sin, px * cos - py * sin
        lanes = np.float32(1.6 + 1.1 * (k % 4))  # per cell: coarse and fine sets
        lane_x = across * lanes + np.float32(k * 7.37)
        lane = np.floor(lane_x)
        slot_length = 2 + 5 * _hash(lane, np.float32(k), seed + 11)
        slot_y = along / slot_length + _hash(lane, np.float32(k), seed + 12) * 19
        slot = np.floor(slot_y)
        middle = 0.2 + 0.6 * _hash(lane, slot, seed + 81 + k)
        away = np.abs(lane_x - lane - middle)
        # The widest scratch reaches this far from its middle: most texels lie beyond it.
        near = np.flatnonzero(away < np.maximum(np.float32(0.0257), least) * lanes)
        lane, slot, slot_y, slot_length, along, away = (
            np.ravel(field)[near] for field in (lane, slot, slot_y, slot_length, along, away))
        # Whole scratches come and go together: a bundle here, clean surface there.
        bundle = _value(lane / lanes * 0.45 + np.float32(k * 3.1),
                        slot * slot_length * 0.45 + np.float32(k * 5.7), seed + 9)
        there = np.flatnonzero(_hash(lane, slot, seed + 121 + k) < _smooth(0.3, 0.75, bundle))
        near = near[there]
        lane, slot, slot_y, slot_length, along, away = (
            field[there] for field in (lane, slot, slot_y, slot_length, along, away))
        size = _hash(lane, slot, seed + 21 + k)
        length = 0.1 + 0.9 * size * size
        t = (slot_y - slot - _hash(lane, slot, seed + 41 + k) * (1 - length)) / length
        t = np.where(_hash(lane, slot, seed + 101 + k) > 0.5, t, 1 - t)
        press = _smooth(0, 0.1, t) * (1 - _smooth(0.55, 1, t))
        force = _hash(lane, slot, seed + 61 + k)
        force = force * force
        cells = length * slot_length
        depth = ((0.1 + 0.9 * force * force) * (0.35 + 0.65 * np.minimum(cells / 0.8, 1))
                 * (1 - 0.7 * _smooth(1.1, 3, cells)))
        width = 0.016 * (0.5 + 1.1 * depth) * (0.75 + 0.25 * press)
        drawn = np.maximum(width, least if least.ndim == 0 else np.ravel(least)[near])
        line = (1 - _smooth(0.15, 1, away / (drawn * lanes))) * (width / drawn)
        # A light touch skips over the surface.
        grip = _smooth(0.25, 0.55, _value(along * 3, lane + k * 31, seed + 13) + 1.5 * depth)
        marks[near] = np.maximum(marks[near], line * press * depth * grip)
    return result


def _fine_fissures(x, y, seed, width=0.022, density=0.62):
    """Short branched fractures instead of a complete closed Voronoi network.

    Each fracture contains a gently bent main fissure and two shorter branches
    whose roots lie on it. The ends fade to a point; there are no cell borders.
    This is a surface mask, not a simulation of structural fracture mechanics.
    """
    ix, iy = np.floor(x), np.floor(y)
    result = np.zeros_like(x)
    for dy in range(-1, 2):
        for dx in range(-1, 2):
            cx, cy = ix + dx, iy + dy
            px = x - cx - _hash(cx, cy, seed)
            py = y - cy - _hash(cx, cy, seed + 21)
            angle = _hash(cx, cy, seed + 51) * np.float32(np.pi)
            along = px * np.sin(angle) + py * np.cos(angle)
            across = px * np.cos(angle) - py * np.sin(angle)
            half_length = 0.20 + _hash(cx, cy, seed + 62) * 0.36
            local_width = width * (0.45 + _hash(cx, cy, seed + 73) * 0.55)
            bend = (_hash(cx, cy, seed + 87) - 0.5) * 0.50
            fissure = _tapered_trace(along, across, half_length, local_width, bend)
            for side, salt in ((-1, 131), (1, 179)):
                root = (_hash(cx, cy, seed + salt) - 0.5) * half_length
                root_across = bend * ((root / half_length) ** 2 - 0.35) * half_length
                branch_angle = side * (0.38 + _hash(cx, cy, seed + salt + 1) * 0.63)
                length = half_length * (0.27 + _hash(cx, cy, seed + salt + 2) * 0.46)
                qa, qb = along - root, across - root_across
                branch_along = qa * np.cos(branch_angle) + qb * np.sin(branch_angle)
                branch_across = qb * np.cos(branch_angle) - qa * np.sin(branch_angle)
                # Shift the branch so its root meets the main trace; the root
                # lies inside the tapered support instead of being another tip.
                branch = _tapered_trace(branch_along - length * 0.40,
                                        branch_across, length * 0.65,
                                        local_width * 0.65, bend * 0.5)
                fissure = np.maximum(fissure, branch * 0.75)
            result = np.maximum(result, fissure * (_hash(cx, cy, seed + 9) < density))
    return result


def _fractured_paint(x, y, seed, width=0.012, density=0.82):
    """Solid paint-loss fragments with angular, ragged and sharp boundaries.

    A seeded convex core plus multiscale boundary breakup gives varied chips.
    The interior stays solid: high-frequency noise only cuts the perimeter, so
    increasing coverage cannot turn the source into blurred cloudy blobs.
    """
    ix, iy = np.floor(x), np.floor(y)
    result = np.zeros_like(x)
    # One shared field per evaluation, not several full noise fields per chip.
    breakup = (_fbm(x * 3.3, y * 3.3, seed + 211, 3) - 0.5) * 0.22
    breakup += (_value(x * 23, y * 23, seed + 257) - 0.5) * 0.055
    for dy in range(-1, 2):
        for dx in range(-1, 2):
            cx, cy = ix + dx, iy + dy
            px = x - cx - _hash(cx, cy, seed)
            py = y - cy - _hash(cx, cy, seed + 21)
            angle = _hash(cx, cy, seed + 51) * np.float32(np.pi)
            qx = px * np.cos(angle) - py * np.sin(angle)
            qy = px * np.sin(angle) + py * np.cos(angle)
            radius = 0.08 + _hash(cx, cy, seed + 62) ** 0.7 * 0.40
            stretch = 0.55 + _hash(cx, cy, seed + 73) * 0.90
            qx, qy = qx / stretch, qy * stretch
            # Unequal opposite sides and oblique cuts make asymmetrical broken
            # flakes, not circular pores, symmetric hexagons or cellular rings.
            boundary = np.maximum(qx * (1 + _hash(cx, cy, seed + 87) * 0.65),
                                  -qx * (0.7 + _hash(cx, cy, seed + 99) * 0.65))
            boundary = np.maximum(boundary, qy * (0.85 + _hash(cx, cy, seed + 111) * 0.65))
            boundary = np.maximum(boundary, -qy * (0.75 + _hash(cx, cy, seed + 127) * 0.55))
            boundary = np.maximum(boundary, (qx * 0.6 - qy * 0.8) * 1.15)
            boundary = np.maximum(boundary, -qx * 0.72 + qy * 0.55)
            distance = boundary - radius + breakup
            fragment = 1 - _smooth(-width, width, distance)
            result = np.maximum(result, fragment * (_hash(cx, cy, seed + 9) < density))
    return result


@measured('source_generation')
def evaluate(kind, u, v, seed=1, scale=8, **params):
    """Evaluate one catalog source as finite float32 grayscale in [0, 1].

    Standard parameters: angle (degrees), width, density, octaves, persistence,
    anisotropy, warp, value. Pattern scale counts repetitions per coordinate unit.
    ``texel`` is the width of a texel in coordinate units (a number, or an array like ``u``),
    which the ``FILTERED`` patterns draw their thin marks for; 0 reads them at the exact point.
    Unknown sources fail explicitly instead of silently substituting a noise.
    """
    try:
        return _evaluate(kind, u, v, seed, scale, **params)
    finally:
        # Every call floors fresh coordinate arrays, so the lattice memo can
        # never hit across calls; kept alive it pins full-raster floors (six
        # float32+uint32 pairs, 768 MiB at 4k) long after evaluation ends.
        _recent_lattice.clear()


def _evaluate(kind, u, v, seed, scale, **params):
    key = str(kind).strip().upper().replace("-", "_").replace(" ", "_")
    key = ALIASES.get(key, key)
    if key not in CATALOG:
        raise ValueError(f"Unknown procedural source: {kind}")
    u, v = np.broadcast_arrays(np.asarray(u, np.float32), np.asarray(v, np.float32))
    if not np.all(np.isfinite(u)) or not np.all(np.isfinite(v)):
        raise ValueError("Procedural coordinates must be finite")
    scale = float(scale)
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("Procedural scale must be finite and positive")
    angle = np.deg2rad(float(params.get("angle", 0)))
    if angle == 0:
        # The default transform needs neither rotation nor float64 temporaries.
        x, y = u * scale, v * scale
    else:
        x = (u * np.cos(angle) - v * np.sin(angle)).astype(np.float32) * scale
        y = (u * np.sin(angle) + v * np.cos(angle)).astype(np.float32) * scale
    seed = int(seed)
    width = max(float(params.get("width", 0.04)), 1e-5)
    density = np.clip(float(params.get("density", 0.55)), 0, 1)
    octaves = params.get("octaves", 4)
    persistence = params.get("persistence", 0.5)
    if key == "SOLID":
        out = np.full_like(x, float(params.get("value", 1)))
    elif key in {"GRADIENT", "LINEAR_GRADIENT"}:
        out = x % 1
    elif key == "RADIAL_GRADIENT":
        out = 1 - np.sqrt((u - params.get("center_x", 0.5)) ** 2
                          + (v - params.get("center_y", 0.5)) ** 2) * scale
    elif key == "PERLIN":
        out = 0.5 + _perlin(x, y, seed) * 0.8
    elif key == "SIMPLEX":
        out = 0.5 + _simplex(x, y, seed) * 0.5
    elif key == "VALUE":
        out = _value(x, y, seed)
    elif key in {"FBM", "FRACTAL", "CLOUD", "RIDGED", "TURBULENCE"}:
        factor = 0.5 if key == "CLOUD" else 1
        out = _fbm(x * factor, y * factor, seed, 6 if key == "FRACTAL" else octaves,
                   persistence, key)
    elif key == "MULTI_FRACTAL":
        out = np.ones_like(x)
        for i in range(min(max(int(octaves), 1), 8)):
            out *= 0.7 + 0.6 * _fbm(x * 2 ** i, y * 2 ** i, seed + i, 1)
        out = out * 0.5
    elif key in {"VORONOI", "CELLULAR", "WORLEY", "HAMMERED_METAL", "ORANGE_PEEL"}:
        a, _, identity = _cells(x, y, seed, need_first=key != "VORONOI",
                                need_second=False, need_identity=key == "VORONOI")
        out = identity if key == "VORONOI" else a
        if key == "CELLULAR":
            out = 1 - _smooth(0, 0.85, a)
        elif key == "HAMMERED_METAL":
            out = 1 - np.sqrt(np.maximum(1 - np.clip(a, 0, 1) ** 2, 0))
        elif key == "ORANGE_PEEL":
            out = _smooth(0, 0.9, a) * 0.65 + _fbm(x * 2, y * 2, seed + 9, 2) * 0.35
    elif key in {"DIRECTIONAL", "ANISOTROPIC", "FIBERS", "BRUSHED_METAL_LINES", "WOOD_PORES"}:
        stretch = float(params.get("anisotropy", 16 if key == "DIRECTIONAL" else 48))
        out = _fbm(x * 4, y / max(stretch, 1), seed, 3)
        if key == "BRUSHED_METAL_LINES":
            out = 0.7 * out + 0.3 * _scratch(x * 2, y * 0.15, seed + 4, width, density, True)
        elif key == "WOOD_PORES":
            out = _smooth(0.53, 0.68, out)
        elif key == "FIBERS":
            out = _smooth(0.3, 0.7, out)
    elif key == "WARPED":
        strength = float(params.get("warp", 2))
        out = _fbm(x + strength * _perlin(x * 0.6, y * 0.6, seed + 21),
                   y + strength * _perlin(x * 0.6, y * 0.6, seed + 73), seed, octaves)
    elif key in {"SCRATCHES", "DIRECTIONAL_SCRATCHES", "GRUNGE_SCRATCHES"}:
        out = _scratch(x, y, seed, width, density, key == "DIRECTIONAL_SCRATCHES")
    elif key in {"WEATHERING_FRONT", "CORROSION_GRAIN", "RUNOFF_TRAILS"}:
        from . import weathering
        function = {"WEATHERING_FRONT": weathering.front, "CORROSION_GRAIN": weathering.grain,
                    "RUNOFF_TRAILS": weathering.runoff}[key]
        out = function(x, y, seed)
    elif key == "TAPERED_SCRATCHES":
        out = _tapered_scratches(x, y, seed, max(float(params.get("width", 0.024)), 1e-5),
                                np.clip(float(params.get("density", 0.34)), 0, 1))
    elif key in {"FINE_SCRATCHES", "DRAG_SCRATCHES"}:
        out = _hairlines(x, y, seed, key == "FINE_SCRATCHES", np.asarray(params.get("texel", 0), np.float32) * scale)
    elif key == "FINE_FISSURES":
        out = _fine_fissures(x, y, seed, max(float(params.get("width", 0.022)), 1e-5),
                            np.clip(float(params.get("density", 0.62)), 0, 1))
    elif key == "FRACTURED_PAINT":
        out = _fractured_paint(x, y, seed, max(float(params.get("width", 0.012)), 1e-5),
                              np.clip(float(params.get("density", 0.82)), 0, 1))
    elif key in {"CRACKS", "GRUNGE_CRACKS", "LEATHER_GRAIN", "RUST_FLAKES"}:
        warp = float(params.get("warp", 0.4))
        a, b, identity = _cells(x + warp * _perlin(x * 1.7, y * 1.7, seed + 9),
                                y + warp * _perlin(x * 1.7, y * 1.7, seed + 13), seed,
                                need_identity=key == "RUST_FLAKES")
        cracks = 1 - _smooth(width * 0.2, width, b - a)
        if key == "LEATHER_GRAIN":
            out = (1 - cracks) * 0.75 + _fbm(x * 9, y * 9, seed + 31, 2) * 0.25
        elif key == "RUST_FLAKES":
            out = (1 - cracks) * (0.3 + identity * 0.7)
        else:
            out = cracks
    elif key == "WOOD_GRAIN":
        bend = _fbm(x * 0.6, y * 0.08, seed, 3)
        ring = 0.5 + 0.5 * np.sin((x + bend * 4) * np.float32(2 * np.pi))
        out = 0.65 * ring ** 0.6 + 0.35 * _fbm(x * 6, y * 0.16, seed + 31, 3)
    elif key == "FABRIC_WEAVE":
        fx, fy = x % 1, y % 1
        alternate = (np.floor(x) + np.floor(y)) % 2
        warp = np.sin(fx * np.pi) ** 0.45
        weft = np.sin(fy * np.pi) ** 0.45
        out = np.where(alternate == 0, warp * (0.8 + 0.2 * weft), weft * (0.8 + 0.2 * warp))
        out *= 0.85 + _value(x * 24, y * 24, seed) * 0.15
    elif key == "MACHINING_LINES":
        radius = np.sqrt((u - 0.5) ** 2 + (v - 0.5) ** 2) * scale
        out = (0.5 + 0.5 * np.sin(radius * 2 * np.pi)) * 0.8 + _fbm(x * 4, y, seed, 2) * 0.2
    elif key in {"CONCRETE_PORES", "RUST_PITTING", "CASTING_NOISE", "DUST_SPECKLES", "GRUNGE_DUST"}:
        radius = float(params.get("radius", 0.12 if "DUST" in key else 0.3))
        out = _pores(x, y, seed, radius, density)
        if key == "CASTING_NOISE":
            out = out * 0.65 + _fbm(x * 2, y * 2, seed + 71, 3) * 0.35
        elif key == "RUST_PITTING":
            out *= _smooth(0.25, 0.7, _fbm(x * 0.4, y * 0.4, seed + 71, 3))
    elif key in {"CONCRETE_AGGREGATE", "STONE_GRAIN", "SAND_GRAIN"}:
        _, _, coarse = _cells(x, y, seed, need_first=False, need_second=False)
        fine = _value(x * 4, y * 4, seed + 17)
        out = coarse * 0.7 + fine * 0.3
        if key == "STONE_GRAIN":
            out = np.where(coarse > 0.6, out, out * 0.25)
        elif key == "SAND_GRAIN":
            out = np.sqrt(out)
    elif key in {"METAL_GRAIN", "PLASTIC_GRAIN", "RUBBER_GRAIN"}:
        out = _fbm(x * 3, y * 3, seed, 3)
        if key == "METAL_GRAIN":
            out = 0.65 * out + 0.35 * _value(x * 12, y * 12, seed + 8)
        elif key == "RUBBER_GRAIN":
            out = _smooth(0.25, 0.75, out)
    elif key in {"GRUNGE_FINE", "GRUNGE_MEDIUM", "GRUNGE_HEAVY", "GRUNGE_DIRT", "GRUNGE_SPOTS", "OXIDATION_SPOTS"}:
        factor = 3 if key == "GRUNGE_FINE" else 0.4 if key == "GRUNGE_HEAVY" else 1
        out = _fbm(x * factor, y * factor, seed, 5)
        if key in {"GRUNGE_SPOTS", "OXIDATION_SPOTS"}:
            out = _smooth(0.48, 0.62, out)
        elif key == "GRUNGE_DIRT":
            out = _smooth(0.3, 0.7, out) * _fbm(x * 4, y * 4, seed + 15, 2)
        elif key == "GRUNGE_HEAVY":
            out = _smooth(0.35, 0.65, out)
    elif key in {"GRUNGE_STREAKS", "GRUNGE_LEAKS"}:
        out = _fbm(x * 2, y * 0.08, seed, 3)
        out = _smooth(0.4, 0.65, out)
        out *= _smooth(0.22, 0.65, _fbm(x * 0.5, y * 0.35, seed + 11, 3))
        if key == "GRUNGE_LEAKS":
            out *= (1 - (y * 0.15 + _value(x, y * 0, seed + 8) * 0.8) % 1) ** 0.6
    elif key == "FINGERPRINTS":
        cx, cy = np.floor(x), np.floor(y)
        dx = (x % 1 - 0.5) * 1.4
        dy = (y % 1 - 0.5) * 0.8
        radius = np.sqrt((dx + 0.12 * np.sin(dy * 9)) ** 2 + dy ** 2)
        ridges = _smooth(0.0, 0.55, np.sin(radius * 170 + _perlin(x, y, seed) * 3))
        out = ridges * (1 - _smooth(0.27, 0.43, radius)) * (_hash(cx, cy, seed) < density)
    elif key == "SWIRLS":
        ix, iy = np.floor(x), np.floor(y)
        out = np.zeros_like(x)
        for dx in range(-1, 2):
            for dy in range(-1, 2):
                cx, cy = ix + dx, iy + dy
                px = x - cx - _hash(cx, cy, seed)
                py = y - cy - _hash(cx, cy, seed + 7)
                radius = np.sqrt(px * px + py * py)
                bands = (radius * 18 + _hash(cx, cy, seed + 11)) % 1
                ring = 1 - _smooth(0.1, 0.22, np.minimum(bands, 1 - bands))
                breakup = _smooth(0.45, 0.7, _value(px * 3, py * 3, seed + 19))
                ring *= (1 - _smooth(0.5, 0.85, radius)) * breakup
                out = np.maximum(out, ring)
    elif key == "SMUDGES":
        out = _smooth(0.4, 0.68, _fbm(x * 0.6, y * 1.8, seed, 4))
        out *= 0.75 + 0.25 * _fbm(x * 0.2, y * 5, seed + 18, 3)
    elif key == "VEINS":
        warped = x + 3.5 * _fbm(x * 0.5, y * 0.5, seed, 5)
        veins = np.abs(np.sin((warped + y * 0.3) * np.pi))
        out = (1 - _smooth(width, width * 4, veins))
        out = np.maximum(out, (1 - _smooth(0.0, width * 0.8,
                             np.abs(_perlin(x * 2 + warped, y * 2, seed + 72)))) * 0.3)
    else:
        fx, fy = x % 1, y % 1
        bx, by = np.minimum(fx, 1 - fx), np.minimum(fy, 1 - fy)
        if key == "CHECKER":
            out = (np.floor(x) + np.floor(y)) % 2
        elif key == "STRIPES":
            out = (fx < np.clip(params.get("duty", 0.5), 0, 1)).astype(np.float32)
        elif key in {"DOTS", "PATTERN"}:
            out = 1 - _smooth(0.3 - width, 0.3, np.sqrt((fx - 0.5) ** 2 + (fy - 0.5) ** 2))
        elif key == "GRID":
            out = 1 - _smooth(width * 0.5, width, np.minimum(bx, by))
        elif key in {"TILE_PATTERN", "BRICK_PATTERN"}:
            if key == "BRICK_PATTERN":
                fx = (x + (np.floor(y) % 2) * 0.5) % 1
                bx = np.minimum(fx, 1 - fx)
            out = _smooth(width * 0.5, width, np.minimum(bx, by))
        elif key == "HEX_PATTERN":
            # Nearest center on two staggered triangular sublattices.
            xx, yy = x, y / np.sqrt(3)
            ax, ay = (xx + 0.5) % 1 - 0.5, ((yy + 0.5) % 1 - 0.5) * np.sqrt(3)
            bx, by = xx % 1 - 0.5, (yy % 1 - 0.5) * np.sqrt(3)
            choose_a = ax * ax + ay * ay < bx * bx + by * by
            dx, dy = np.where(choose_a, ax, bx), np.where(choose_a, ay, by)
            edge = 0.5 - np.maximum(np.abs(dx), np.abs(dx) * 0.5 + np.abs(dy) * np.sqrt(3) * 0.5)
            out = _smooth(width * 0.5, width, edge)
        else:
            raise AssertionError(f"Unimplemented source: {key}")
    return np.clip(np.nan_to_num(out, nan=0, posinf=1, neginf=0), 0, 1).astype(np.float32)
