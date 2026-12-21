"""Periodic material structure, in tile units. All masks are unlit linear coverage."""

import numpy as np

from .filters import _smooth


def noise(u, v, seed, nx, ny=None):
    """Sample a continuous lattice after warping, including across negative UV seams."""
    ny = ny or nx
    p = np.random.default_rng(seed).random((ny, nx), dtype=np.float32)

    def sample(coord, size):
        t = coord * size
        i = np.floor(t).astype(np.int32)
        f = t - i.astype(np.float32)
        return i % size, (i + 1) % size, f * f * f * (10 + f * (6 * f - 15))

    x, xx, a = sample(u, nx)
    y, yy, b = sample(v, ny)
    return (1 - b) * ((1 - a) * p[y, x] + a * p[y, xx]) + b * ((1 - a) * p[yy, x] + a * p[yy, xx])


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


def pebbles(u, v, seed, n, fold, grain):
    """Rounded leather lobes. Larger folds compress the smaller cells on one side."""
    x = u + 0.037 * (fold - 0.5) + 0.004 * (grain - 0.5)
    y = v + 0.018 * (noise(u, v, seed + 11, 7, 13) - 0.5) + 0.002 * noise(u, v, seed + 12, 107)
    # Work with an elongated grain and break the regularity of each boundary.
    near, far = cells(x, y * 2, 43, seed + 13)
    body = _smooth(0.005, 0.32 + 4 / n, far - near)
    fold_line = np.abs(noise(x, y, seed + 14, 11, 22) - 0.48)
    pressure = 1 - _smooth(0.0, 0.064, fold_line)
    crown = body * (1 - 0.43 * np.minimum(1, near)) * (1 - 0.34 * pressure)
    return 0.78 * crown + 0.14 * grain + 0.08 * fold


def crazing(u, v, seed, n, count, front, grit):
    """Fired glaze. Break the secondary cracks into branches ending at the primary ones."""
    x = (
        u
        + (0.38 * (noise(u, v, seed + 3, 9) - 0.5) + 0.19 * (front - 0.5) + 0.04 * (grit - 0.5))
        / count
    )
    y = (
        v
        + (0.35 * (noise(u, v, seed + 4, 7) - 0.5) + 0.08 * (noise(u, v, seed + 5, 43) - 0.5))
        / count
    )

    def cracks(scale, width, key):
        first, second = cells(x, y, scale, key)
        # Keep subpixel lines narrow in the exported height and at preview size.
        footprint = 1.1 * scale / n
        w = width * scale * (0.7 + 0.6 * front)
        return (1 - _smooth(0, footprint, second - first - w * 0.45)) * np.minimum(
            1, 1.8 * w / footprint
        )

    coarse = cracks(count, 0.00165, seed + 6)
    branches = cracks(count * 3, 0.00088, seed + 7)
    return np.maximum(coarse, branches * _smooth(0.27, 0.72, front) * 0.79)


def turning(u, v, seed, n, count):
    """Fine cutting lines with slow tool drift and varying pressure, along V."""
    drift = noise(u, v, seed, 8, 3)
    p = u + (drift - 0.5) * 0.003
    broad = noise(p, v, seed + 1, 7 * count, 3)
    grooves = noise(p, v, seed + 2, 19 * count, 7)
    fine = noise(u, v, seed + 3, 39 * count, 15)

    # Above Nyquist fall back to the mean instead of introducing false ridges.
    def limit(a, frequency):
        return (a - 0.5) * min(1.0, n / (1.65 * frequency))

    return (
        0.5
        + 0.42 * limit(broad, 7 * count)
        + 0.39 * limit(grooves, 19 * count)
        + 0.19 * limit(fine, 39 * count)
    )


def pores(u, v, seed, n, count):
    """Small irregular pits in clusters, each tapered away from its own center."""
    size = count * 4
    x = u + 0.004 * noise(u, v, seed, 28)
    y = v + 0.005 * noise(u, v, seed + 1, 34)
    r, _ = cells(x, y, size, seed + 2)
    scatter = noise(u, v, seed + 3, size)
    density = 0.65 * scatter + 0.35 * noise(u, v, seed + 4, 17)
    alpha = 1 - _smooth(0.012, 0.106 + 0.85 * size / n, r)
    return alpha * _smooth(0.28, 0.69, density) * min(1.0, 0.23 * n / size)


def mineral(u, v, seed, count, front, grit):
    """Aggregate crystalline deposits into islands with broken scalloped margins."""
    x = u + (0.7 * noise(u, v, seed, 8) + 0.3 * front) / count
    y = v + (0.8 * noise(u, v, seed + 1, 9) + 0.2 * grit) / count
    low = noise(x, y, seed + 2, count)
    mid = noise(x, y, seed + 3, 3 * count)
    ridges = 1 - np.abs(noise(x, y, seed + 4, 7 * count) * 2 - 1)
    t = 0.34 * low + 0.21 * mid + 0.16 * ridges + 0.17 * front + 0.12 * grit
    return _smooth(0.40, 0.64, t) * (0.56 + 0.44 * grit)


def rim(u, v, seed, count, front, grit):
    """Abrasion on the two cut ends of a wrapped strip. Never frame a seamless tile by default."""
    reach = 0.012 + 0.047 * noise(u, v, seed, 2, count)
    hit = (
        0.27 * noise(u, v, seed + 1, 6, 2 * count)
        + 0.24 * noise(u, v, seed + 2, 24, 9 * count)
        + 0.27 * front
        + 0.22 * grit
    )
    d = np.abs((u + 0.5) % 1 - 0.5)
    pressure = 0.46 * (noise(u, v, seed + 3, 3, count) - 0.5)
    return _smooth(0.36, 0.535, hit + pressure - 0.48 * d / reach)
