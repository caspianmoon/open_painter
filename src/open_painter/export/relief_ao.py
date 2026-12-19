"""Local ambient visibility from final displacement, before UV padding.

The same horizon estimator serves the mesh exporter and periodic material tiles.
Only the height signal is considered here. Authored/baked AO stays independent.
"""

import numpy as np


def visibility(height, distance, radius=8, *, charts=None, metric=None, repeat=False):
    """Average four pairs of opposing horizons. A constant slope cancels out.

    Rows increase with V. metric is the inverse tangent-space Jacobian from
    surface_normal._uv_metric. Without it a tile spans one world unit.
    Stop each ray at its first chart boundary, including holes in a chart.
    """
    h = np.asarray(height, dtype=np.float32)
    n, w = h.shape
    out = np.ones_like(h)
    if distance <= 0 or radius < 1 or np.ptp(h) < 1e-8:
        return out
    cols = np.arange(w)[None, :]
    for start in range(0, n, 128):
        band = slice(start, start + 128)
        center = h[band]
        rows = np.arange(start, start + len(center))[:, None]
        occluded = np.zeros_like(center)
        for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
            du, dv = dx / w, dy / n
            if metric is None:
                scale = np.float32(distance / np.hypot(du, dv))
            else:
                # du = a * tx + b * ty, dv = c * ty
                a, b, c = np.moveaxis(metric[band], -1, 0)
                ty = dv / np.maximum(c, 1e-12)
                tx = (du - b * ty) / np.maximum(a, 1e-12)
                scale = distance / np.maximum(np.hypot(tx, ty), 1e-12)
            pair = np.zeros_like(center)
            paired = np.ones(center.shape, bool)
            for sign in (-1, 1):
                slope = np.full_like(center, -np.inf)
                valid = np.ones(center.shape, bool) if charts is None else charts[band] > 0
                for step in range(1, radius + 1):
                    x, y = cols + dx * sign * step, rows + dy * sign * step
                    if not repeat:
                        valid &= (x >= 0) & (x < w)
                        valid &= (y >= 0) & (y < n)
                    y, x = y % n, x % w
                    if charts is not None:
                        valid &= charts[y, x] == charts[band]
                    np.maximum(slope, (h[y, x] - center) / step, out=slope, where=valid)
                # A missing side gives no reference slope. Omit that pair
                # rather than adding a dark line on a tilted chart border.
                paired &= np.isfinite(slope)
                slope[~np.isfinite(slope)] = 0
                slope *= scale
                pair += slope / np.hypot(1, slope)
            occluded += np.where(paired, np.maximum(pair, 0), 0)
        out[band] -= occluded / 8
    return np.clip(out, 0, 1)


def combine(ts, ao, height, strength):
    """Attenuate AO only where the accumulated height actually blocks light."""
    from .surface_normal import _uv_metric

    if strength <= 0 or ts.height_distance <= 0 or np.ptp(height[..., 0]) < 1e-8:
        return ao
    n = height.shape[0]
    metric, charts = _uv_metric(ts, n)
    horizon = visibility(
        height[..., 0], ts.height_distance, max(2, min(16, n // 128)), charts=charts, metric=metric
    )
    result = ao.copy()
    result[..., :3] *= (1 - strength * (1 - horizon))[..., None]
    return result
