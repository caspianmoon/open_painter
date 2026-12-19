"""Art-directed masks. UVs are on a torus, so every motif repeats at the tile boundary."""

import numpy as np

from ..texture_engine.filters import _smooth
from ..texture_engine.tiles import field


def cells(x, y, count, seed):
    """Distance to nearest two jittered centres, reusing each across the seam."""
    rng = np.random.default_rng(seed)
    offset = 0.14 + 0.72 * rng.random((count, count, 2), dtype=np.float32)
    u, v = x * count, y * count
    ix, iy = np.floor(u).astype(np.int32), np.floor(v).astype(np.int32)
    first = np.full(np.broadcast_shapes(x.shape, y.shape), np.inf, np.float32)
    second = first.copy()
    for j in (-1, 0, 1):
        for i in (-1, 0, 1):
            a, b = ix + i, iy + j
            centres = offset[b % count, a % count]
            d = (u - a.astype(np.float32) - centres[..., 0]) ** 2 + (
                v - b.astype(np.float32) - centres[..., 1]
            ) ** 2
            second = np.minimum(second, np.maximum(first, d))
            first = np.minimum(first, d)
    return np.sqrt(first), np.sqrt(second)


def motif(kind, n, seed, count, direction, masks):
    axis = (np.arange(n, dtype=np.float32) + 0.5) / n
    x, y = axis[None, :], axis[:, None]
    if direction == "horizontal":
        x, y = y, x
    elif direction in ("rising", "falling"):
        x, y = (x - y, x + y) if direction == "rising" else (x + y, y - x)
    macro = field(n, seed + 201, 6)
    grit = masks["oxide"]
    if kind in ("cracks", "hammer"):
        warp = (macro - 0.5) * 0.45 + (masks["front"] - 0.5) * 0.23 + (grit - 0.5) * 0.045
        a, b = cells(
            x + warp / count, y + (field(n, seed + 202, 9) - 0.5) * 0.33 / count, count, seed + 203
        )
        if kind == "hammer":
            return 1 - _smooth(0, 0.6, a)
        gap = b - a
        width = 0.012 + 0.036 * macro + 0.006 * grit
        return (1 - _smooth(0, max(0.012, 0.7 * count / n), gap - width)) * (0.72 + 0.28 * grit)
    if kind == "veins":
        wave = np.sin(np.pi * (count * x + 2.8 * macro + 0.59 * masks["front"] + 0.07 * grit))
        return np.exp(-np.abs(wave) * 9)
    if kind == "rings":
        r = np.hypot((x * count + 0.5) % 1 - 0.5, (y * count + 0.5) % 1 - 0.5)
        return 1 - _smooth(0.026, 0.026 + max(0.009, count / n), np.abs(r - 0.34))
    if kind == "halftone":
        r = np.hypot((x * count + 0.5) % 1 - 0.5, (y * count + 0.5) % 1 - 0.5)
        return 1 - _smooth(0, max(0.012, count / n), r - 0.05 - 0.38 * macro)
    if kind == "stripes":
        edge = np.abs((x * count + 0.5) % 1 - 0.5)
        return np.broadcast_to(1 - _smooth(0.115, 0.115 + count / n, edge), (n, n))
    if kind == "flecks":
        return _smooth(0.7, 0.91, field(n, seed + 207, min(460, count * 12)) * 0.76 + grit * 0.24)
    if kind in ("brush", "streaks"):
        # A looping, slightly wandering comb. Two frequencies split broad
        # bristle bundles into fine filaments without a UV seam.
        drift = 0.24 * macro + 0.13 * masks["front"]
        frequency = min(count * 7, 192)
        fibres = 0.5 + 0.5 * np.cos(2 * np.pi * (frequency * x + drift))
        bundles = 0.5 + 0.5 * np.sin(2 * np.pi * (count * x + drift))
        return np.clip(fibres * 0.32 + bundles * 0.43 + 0.25 * grit, 0, 1)
    raise ValueError("Unknown mask")


def runoff(source, masks, seed):
    """Transport deposits toward decreasing V from breaches in the surface."""
    n = len(source)
    streaks = field(n, seed + 403, 124, 5)
    flow = field(n, seed + 404, 18, 7)
    trail = np.zeros_like(source)
    for k in range(1, 20):
        step = max(1, round(n * 0.17 * (k / 19) ** 1.6))
        trail = np.maximum(trail, np.roll(source, -step, axis=0) * (1 - k / 20))
    return np.clip(
        trail
        * (1 - source)
        * _smooth(0.26, 0.78, 0.72 * streaks + 0.28 * flow)
        * (0.64 + 0.36 * masks["oxide"]),
        0,
        1,
    )
