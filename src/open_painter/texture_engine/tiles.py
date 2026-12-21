"""Seamless material fields sampled at UV texel centres, bottom row first."""

import numpy as np

from ..generators.edge_wear import edge_wear
from .filters import _smooth, height_to_normal
from .grain import noise, pebbles
from .procedurals import _tapered_trace


def _axis(n, period):
    p = (np.arange(n, dtype=np.float32) + 0.5) * (period / n)
    a = p.astype(np.int32)
    f = p - a.astype(np.float32)
    return a % period, (a + 1) % period, f * f * (3 - 2 * f)


def field(n, seed, columns, rows=None):
    """Value noise with a wrapped lattice, independent of the output size."""
    rows = rows or columns
    lattice = np.random.default_rng(seed).random((rows, columns), dtype=np.float32)
    a, b, t = _axis(n, columns)
    along = lattice[:, a] * (1 - t) + lattice[:, b] * t
    a, b, t = _axis(n, rows)
    return along[a] * (1 - t[:, None]) + along[b] * t[:, None]


def _abrasion(n, seed):
    """Bin finite pressure marks on a torus, including tips crossing the seam."""
    rng = np.random.default_rng(seed)
    mask = np.zeros((n, n), np.float32)
    for _ in range(175):
        x, y, r, angle, width, bend, weight = rng.random(7)
        a = (angle - 0.5) * np.pi
        length = 0.008 + r**3 * 0.09
        radius = int(np.ceil((length * 1.1 + 0.004) * n))
        i = np.arange(-radius, radius + 1)
        cols, rows = i + int(n * x), i + int(n * y)
        u = (cols.astype(np.float32) + 0.5) / n - np.float32(x)
        v = (rows[:, None].astype(np.float32) + 0.5) / n - np.float32(y)
        c, s = np.float32(np.cos(a)), np.float32(np.sin(a))
        trace = _tapered_trace(
            u * c + v * s,
            v * c - u * s,
            np.float32(length),
            np.float32(0.65 / n + 0.0015 * width),
            np.float32((bend - 0.5) * 0.16),
        )
        key = np.ix_(rows % n, cols % n)
        mask[key] = np.maximum(mask[key], trace * (0.35 + 0.65 * weight))
    return mask


def fields(n, seed, material, pattern, wear):
    """Share grain, damage fronts and edge masks across physical channels."""
    uv = (np.arange(n, dtype=np.float32) + 0.5) / n
    u, v = uv[None, :], uv[:, None]
    macro = field(n, seed, 5)
    mid = field(n, seed + 1, 17)
    fine = field(n, seed + 2, 67)
    grit = field(n, seed + 3, 227)
    # Offset the broad shapes by a periodic vector field to break the grid.
    offset_x = field(n, seed + 7, 11) + 0.35 * fine
    offset_y = field(n, seed + 8, 11) + 0.35 * grit
    # Sample at continuous coordinates. Quantizing the displacement first made
    # damage boundaries develop stair steps and shift when changing resolution.
    x, y = u + 0.047 * offset_x, v + 0.047 * offset_y
    coarse = noise(x, y, seed, 5)
    middle = noise(x + y, x - y, seed + 1, 13)
    front = 0.42 * coarse + 0.26 * middle + 0.19 * fine + 0.13 * grit
    # A second field carries material-specific microstructure. Islands of
    # damage grow across it without inflating the height of the whole island.
    family = material.family
    if family == "WOOD":
        warp = field(n, seed + 4, 13, 3)
        # Fibres bend around elongated knots. Wrapped distances keep the
        # rings intact where a knot straddles a repeat boundary.
        # Different cuts through the growth rings produce alternating straight
        # and cathedral figure. Index by the staggered board, never by texel.
        if pattern == "boards":
            column = np.floor(u * 6).astype(int)
            course = np.floor(v * 2 + 0.5 * (column % 2)).astype(int) % 2
            board = column + 6 * course
            rng = np.random.default_rng(seed + 29)
            centres, width, skew, depth, tone = rng.random((5, 12), dtype=np.float32)
            t = (v * 2 + 0.5 * (column % 2)) % 1 - 0.5
            x = u * 6 - column - 0.5 + (centres[board] - 0.5) * 1.3 + t * (skew[board] - 0.5) * 0.38
            radial = np.hypot(x, (0.12 + 0.7 * depth[board]) + t * 0.51)
            phase = radial * (6 + width[board] * 7) + warp * 0.88 + macro * 0.18
        else:
            # A rift cut through arched annual rings. Use an integer number of
            # cycles around each axis so ends still join after domain warping.
            bend = 0.048 * np.sin(2 * np.pi * (v + 0.09 * macro)) + 0.03 * warp
            radial = np.sin(2 * np.pi * (u + bend))
            phase = 18 * np.hypot(radial, 0.54 + 0.27 * np.cos(2 * np.pi * v)) + 0.36 * macro
        for x, y in np.random.default_rng(seed + 30).random((5, 2), dtype=np.float32):
            dx, dy = (u - x + 0.5) % 1 - 0.5, (v - y + 0.5) % 1 - 0.5
            r2 = (dx / 0.026) ** 2 + (dy / 0.067) ** 2
            falloff = np.exp(-r2)
            phase = phase + falloff * (2.8 * np.sqrt(r2) + 1.2 * np.tanh(dx * 140))
        # Fibres follow the distorted cut, including through the knots. Pores
        # cluster on the earlywood side rather than striping the whole board.
        phase = phase.astype(np.float32) + 0.12 * field(n, seed + 15, 43, 11)
        growth = np.sin(np.float32(2 * np.pi) * phase) * 0.5 + 0.5
        base = u + 0.022 * (warp - 0.5) + 0.003 * (mid - 0.5)
        fibre = noise(base, v, seed + 5, 229, 14)
        vessel = _smooth(0.52, 0.85, noise(base, v, seed + 16, 413, 57))
        grain = 0.24 * fibre + 0.15 * macro + 0.29 * growth**5 + 0.32 * vessel * (1 - 0.72 * growth)
        if pattern == "boards":
            grain = grain * 0.88 + tone[board] * 0.21
    elif family == "TEXTILE":
        x, y = u * 48, v * 48
        if material.id == "DENIM":
            x = x + y * 0.5
        weft = np.cos(2 * np.pi * x) * np.cos(2 * np.pi * y)
        grain = 0.2 + 0.28 * weft + 0.45 * grit + 0.15 * mid
    elif family == "METAL" and material.id != "CAST_IRON":
        grain = 0.54 * field(n, seed + 4, 13, 248) + 0.34 * grit + 0.12 * macro
    elif material.id == "MARBLE":
        veins = np.sin(2 * np.pi * (u * 2 + v + macro + 0.5 * mid + 0.15 * fine))
        grain = 0.62 + 0.23 * front - 0.58 * np.exp(-45 * veins * veins)
    elif family == "LEATHER":
        grain = pebbles(u, v, seed + 70, n, macro, fine)
    else:
        grain = 0.35 * mid + 0.25 * fine + 0.4 * grit
        if family == "MINERAL":
            grain -= 0.38 * _smooth(0.7, 0.89, 0.7 * grit + 0.3 * fine)
    grain = np.clip(grain, 0, 1)
    recess = np.zeros_like(front)
    if pattern == "hex":
        # Two staggered lattices, eight columns and five pairs of rows.
        # Signed distance to the bisectors gives a level grout width.
        def cell(offset):
            x = np.abs((u * 8 + offset + 0.5) % 1 - 0.5)
            y = np.abs((v * 5 + offset + 0.5) % 1 - 0.5) * (8 / 5)
            b = 0.8
            length = np.float32(np.hypot(0.5, b))
            return np.minimum(0.5 - x, (length**2 / 2 - 0.5 * x - b * y) / length)

        # The alternating centres shift by half a column and half a row.
        d = np.maximum(cell(0), cell(0.5)) / 8 + 0.001 * (front - 0.5)
        recess = 1 - _smooth(0.001, 0.005, d)
        crest = 1 - _smooth(0.0005, 0.007, np.abs(d - 0.005))
    elif pattern != "continuous":
        nx, ny = {"panels": (3, 3), "boards": (6, 2), "brick": (4, 8)}[pattern]
        x, y = u * nx, v * ny
        if pattern == "brick":
            x = x + 0.5 * (np.floor(y) % 2)
        if pattern == "boards":
            y = y + 0.5 * (np.floor(x) % 2)
        d = np.minimum(np.abs((x + 0.5) % 1 - 0.5) / nx, np.abs((y + 0.5) % 1 - 0.5) / ny)
        bevel = {"panels": 0.004, "boards": 0.003, "brick": 0.007}[pattern]
        d = d + bevel * (front - 0.5) * (1.5 if pattern == "brick" else 0.4)
        recess = 1 - _smooth(0.15 * bevel, 1.35 * bevel, d)
        crest = 1 - _smooth(0.1 * bevel, 2.3 * bevel, np.abs(d - bevel))
    else:
        # A continuous tile has no artificial frame. Only raised grain wears.
        crest = _smooth(0.65, 0.94, grain) * 0.55
    edges = edge_wear(crest, 1 - recess, _smooth(0.25, 0.7, front), wear, 1.5, 0.85)
    return {
        "grain": grain,
        "front": front,
        "oxide": 0.38 * fine + 0.62 * grit,
        "stains": field(n, seed + 10, 30, 4),
        "edges": edges,
        "cavities": np.maximum(recess, _smooth(0.76, 1, 1 - grain)),
        "recess": recess,
        "scratches": _abrasion(n, seed + 6),
        "chips": _smooth(0.57, 0.66, front),
    }


def tile_normal(height, distance):
    """One texel of periodic halo keeps the height gradient continuous at repeats."""
    return height_to_normal(np.pad(height, 1, mode="wrap"), distance * len(height))[1:-1, 1:-1]
