"""Measure a low-resolution stack snapshot over assigned UV texels.

Comparison uses an independent evaluator with the chosen layer hidden. No authored
visibility, preview textures, selection, exported files or undo history are changed.
"""

import numpy as np

from ..constants import DEFAULTS
from ..evaluation.composite import Composer
from ..evaluation.image_snapshots import ImageSnapshots
from ..evaluation.mask_eval import evaluate_masks
from ..evaluation.raster_cache import RasterCache
from ..evaluation.snapshots import capture
from ..geometry.snapshots import targets
from ..geometry.uv_rasterizer import rasterize
from .pbr_review import MIDDLE_METALLIC, findings, where


def region(ts, n, bounds):
    u0, v0, u1, v1 = bounds
    if u1 <= u0 or v1 <= v0:
        raise ValueError("Use increasing UV bounds")
    valid = np.zeros((n, n), bool)
    with targets(ts) as objects:
        for obj in objects:
            triangles = obj["uv"][obj["tri_loops"]]
            for start in range(0, len(triangles), 1024):
                y, x, _, _ = rasterize(triangles[start : start + 1024], n)
                valid[y, x] = True
    uv = (np.arange(n) + 0.5) / n
    valid &= (uv >= u0) & (uv < u1)
    valid &= ((uv >= v0) & (uv < v1))[:, None]
    if not valid.any():
        raise ValueError(
            "No assigned mesh texels in this UV region. Check UVs or widen the region."
        )
    return valid


def fraction(mask):
    return round(float(np.mean(mask)), 6)


def stats(values):
    percentiles = np.percentile(values, [0, 5, 50, 95, 100])
    return dict(
        mean=round(float(values.mean()), 6),
        **dict(
            zip(("min", "p05", "median", "p95", "max"), [round(float(p), 6) for p in percentiles])
        ),
    )


def summary(channel, values):
    if not np.isfinite(values).all():
        raise ValueError(f"{channel} contains non-finite samples")
    if channel == "NORMAL":
        vec = values * 2 - 1
        lengths = np.linalg.norm(vec, axis=1)
        valid = lengths > 1e-8
        tilt = np.degrees(np.arccos(vec[valid, 2].clip(-1, 1)))
        return dict(
            tilt_degrees=stats(tilt) if valid.any() else None,
            degenerate=fraction(~valid),
            back_facing=fraction(vec[:, 2] < 0),
        )
    result = {}
    if channel in ("BASE_COLOR", "EMISSION"):
        result["mean_linear_rgb"] = [round(float(v), 6) for v in values.mean(axis=0)]
        scalar = values @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    else:
        scalar = values[:, 0]
    result.update(
        stats(scalar), near_black=fraction(scalar <= 0.001), near_white=fraction(scalar >= 0.999)
    )
    if channel == "METALLIC":
        result["intermediate"] = fraction((scalar > 0.1) & (scalar < 0.9))
        result["middle"] = fraction((scalar >= MIDDLE_METALLIC[0]) & (scalar <= MIDDLE_METALLIC[1]))
    return result


def holders(view, n, valid, cache, resources):
    """The visible top-level layers, bottom to top, each with its mask on the measured texels:
    the parts a stack divides the surface into. One without a mask covers them all."""
    result = []
    for layer in view.layers:
        if layer.parent_id or not layer.visible:
            continue
        mask = np.broadcast_to(evaluate_masks(view, layer, n, 0, n, cache, resources), (n, n))
        result.append((layer.name, mask[valid]))
    return result


def inspect(ts, channels, *, layer_id="", bounds=(0, 0, 1, 1), size=256):
    """Cooperative report over a frozen stack. A changed set cancels the reading."""
    from ..evaluation.dependencies import geometry_key

    serial = ts.edit_serial
    stamp = geometry_key(ts.id_data, ts)
    n = min(size, int(ts.resolution))
    snapshot = capture(ts, n / int(ts.resolution)).replaced(resolution=str(n))
    valid = region(ts, n, bounds)
    result = dict(sample_size=n, texels=int(valid.sum()), channels={}, notes=[])
    channels = list(dict.fromkeys(channels))
    versions = [snapshot]
    if layer_id:
        layer = next((item for item in snapshot.layers if item.id == layer_id), None)
        if layer is None:
            raise ValueError("Choose a layer in the current set")
        result["layer"] = layer_id
        versions.append(
            snapshot.replaced(
                layers=tuple(
                    item.replaced(visible=False) if item.id == layer_id else item
                    for item in snapshot.layers
                )
            )
        )
        if not layer.visible:
            result["notes"].append("This layer is already hidden.")
    originals, measured = {}, {}
    for index, view in enumerate(versions):
        resources = RasterCache()
        resources.geometry_stamp = (stamp, n)
        cache = ImageSnapshots(resources, serial)
        try:
            if layer_id and not index:
                mask = np.broadcast_to(
                    evaluate_masks(view, layer, n, 0, n, cache, resources), (n, n)
                )[valid]
                result["mask"] = dict(
                    mean=fraction(mask),
                    above_half=fraction(mask >= 0.5),
                    nonzero=fraction(mask > 0.001),
                )
                if not result["mask"]["nonzero"]:
                    result["notes"].append("The mask is empty on the sampled surface.")
            for key in channels:
                yield ("Comparing " if index else "Measuring ") + key
                if serial != ts.edit_serial:
                    raise ValueError("The stack changed during measurement. Measure it again.")
                composer = Composer(view, key, n, cache, resources)
                rgb, _ = composer.compose("", 0, n, DEFAULTS[key][: composer.components], set(), 1)
                values = np.broadcast_to(rgb, (n, n, composer.components))[valid]
                if key == "NORMAL":
                    vector = values * 2 - 1
                    norm = np.linalg.norm(vector, axis=1, keepdims=True)
                    values = 0.5 + 0.5 * np.divide(
                        vector, norm, out=np.zeros_like(vector), where=norm > 1e-8
                    )
                values = np.clip(values, 0, 1)
                if not index:
                    result["channels"][key] = summary(key, values)
                    if key in ("BASE_COLOR", "ROUGHNESS", "METALLIC"):
                        measured[key] = values
                    if layer_id:
                        originals[key] = values
                else:
                    diff = np.abs(originals[key] - values)
                    result["channels"][key]["contribution"] = dict(
                        changed=fraction(diff.max(axis=1) > 1 / 255),
                        mean_absolute_delta=round(float(diff.mean()), 6),
                        max_delta=round(float(diff.max()), 6),
                    )
            if not index and measured:
                # Each finding says which masked layers it lies under, so the next look goes
                # to that folder instead of to every layer in turn.
                found = findings(measured)
                covers = []
                if any(texels is not None for _, texels in found):
                    yield "Locating the findings"
                    covers = holders(view, n, valid, cache, resources)
                result["checks"] = [sentence + where(texels, covers) for sentence, texels in found]
        finally:
            resources.clear()
    if geometry_key(ts.id_data, ts) != stamp or serial != ts.edit_serial:
        raise ValueError("The surface changed during measurement. Measure it again.")
    if layer_id and not any(
        item["contribution"]["changed"] for item in result["channels"].values()
    ):
        result["notes"].append(
            "Hiding the layer changes no sampled channel by more than 1/255. "
            "Check visibility, masks, overrides and detail smaller than one sample."
        )
    return result
