"""Clean the grain out of a baked occlusion map.

Cycles casts one occlusion ray at every sample, so a texel baked at 16 samples holds one of 17
greys and open surfaces come out peppered. Masks that collect dirt multiply that map many times
over: the pepper, not the crevices, decides where the dirt lies. Cycles does not denoise bakes.

How far a texel may be off is known, though. A share ``v`` of hits over ``rays`` rays spreads by
``v (1 - v) / rays``, so neighbours that differ by less than that say the same and are averaged,
while a step larger than chance is a crease and stays. Texels of different UV islands never mix:
they lie next to each other in the image, not on the model.
"""

import numpy as np

REACHES = (1, 2, 4)  # texels between the taps of each pass
TOLERANCE = 8.0  # a difference of this many variances (squared) weighs 1/e
ROWS = 128  # a band of rows whose arrays stay in the processor's cache


def _taps(rows, columns, pad, reach):
    """The eight neighbours at ``reach`` texels: (weight, window into a band padded by ``pad``)."""
    for down in (-reach, 0, reach):
        for across in (-reach, 0, reach):
            if down or across:
                yield (
                    np.float32(0.0625 if down and across else 0.125),
                    (
                        slice(pad + down, pad + down + rows),
                        slice(pad + across, pad + across + columns),
                    ),
                )


def _bands(values, island, pad):
    """Band by band: its rows, and ``values`` and ``island`` there with ``pad`` texels around them.

    The caller may write to ``values`` as it goes: a band shows what was there before. Copies of
    whole images would take gigabytes at 8192.
    """
    rows, columns = values.shape
    above = np.zeros((pad, columns), values.dtype)
    for start in range(0, rows, ROWS):
        stop = min(start + ROWS, rows)
        first, last = max(start - pad, 0), min(stop + pad, rows)
        held = np.zeros((stop - start + 2 * pad, columns + 2 * pad), values.dtype)
        around = np.full(held.shape, -1, island.dtype)
        held[:pad, pad:-pad] = above
        held[pad : last - start + pad, pad:-pad] = values[start:last]
        around[first - start + pad : last - start + pad, pad:-pad] = island[first:last]
        above = held[stop - start : stop - start + pad, pad:-pad].copy()
        yield slice(start, stop), held, around


def _spread(values, island, rays, pad):
    """The variance chance gives each texel, from the mean of its own surroundings."""
    spread = np.empty_like(values)
    for band, held, around in _bands(values, island, pad):
        own = island[band]
        total, count = values[band].copy(), np.ones(own.shape, np.float32)
        for reach in (1, 2):
            for _, window in _taps(*own.shape, pad, reach):
                same = around[window] == own
                total += held[window] * same
                count += same
        mean = np.clip(total / count, 0, 1)
        # One ray more or less is never a difference, also where every neighbour is open: a lone
        # hit there would stay as a dot.
        spread[band] = np.maximum(mean * (1 - mean) / np.float32(rays), np.float32(1 / rays**2))
    return spread


def clean(values, island, rays):
    """``values`` (n, n) without the grain of ``rays`` rays a texel; ``island`` is -1 outside."""
    values = np.array(values, np.float32, order="C")
    if rays < 1 or not (island >= 0).any():
        return values
    pad = max(REACHES)
    spread = _spread(values, island, rays, pad)
    for reach in REACHES:
        for band, held, around in _bands(values, island, pad):
            here, own = values[band], island[band]
            slope = np.float32(-1) / (np.float32(TOLERANCE) * spread[band])
            total = np.float32(0.25) * here
            weight = np.full_like(here, 0.25)
            squares = np.full_like(here, 0.0625)
            for near_weight, window in _taps(*own.shape, pad, reach):
                near = held[window]
                share = near - here
                share *= share
                share *= slope
                np.exp(share, share)
                share *= near_weight
                share *= around[window] == own
                total += share * near
                weight += share
                squares += share * share
            spread[band] = spread[band] * squares / (weight * weight)
            values[band] = np.where(own >= 0, total / weight, here)
    return values


def island_raster(stage, parts, side):
    """The UV island at every texel that ``stage`` bakes, numbered over all parts; -1 elsewhere."""
    from ..geometry.pieces import islands
    from ..geometry.uv_rasterizer import draw

    raster = np.full((side, side), -1, np.int32)
    for beneath in stage.turns():
        first = 0
        for part in parts:
            mesh = stage.copies[part.low].data
            layer = next((uv for uv in mesh.uv_layers if uv.active_render), mesh.uv_layers.active)
            if layer is None or not len(mesh.polygons):
                continue
            number = islands(mesh, layer.name)
            with stage.turn(part, beneath):
                mesh.calc_loop_triangles()
                count = len(mesh.loop_triangles)
                loops, slot, polygon = (
                    np.empty(count * 3, np.int32),
                    np.empty(count, np.int32),
                    np.empty(count, np.int32),
                )
                mesh.loop_triangles.foreach_get("loops", loops)
                mesh.loop_triangles.foreach_get("material_index", slot)
                mesh.loop_triangles.foreach_get("polygon_index", polygon)
            # Faces that a partial bake leaves out, or that take another turn, have a slot of their own.
            baked = np.isin(
                slot, [ref.slot_index for ref in stage.ts.assignments if ref.object == part.low]
            )
            uv = np.empty(len(mesh.loops) * 2, np.float32)
            layer.data.foreach_get("uv", uv)
            if beneath is not True or part.low in stage.beneath:
                draw(
                    uv.reshape(-1, 2)[loops.reshape(-1, 3)[baked]],
                    first + number[polygon[baked]],
                    raster,
                )
            first += int(number.max()) + 1
    return raster


def finish(values, island, rays, margin):
    """A whole baked image (n, n, 4) with its islands cleaned and their margin laid anew.

    A texel without alpha was never baked, though ``island`` counts it in: Cycles may leave out
    one whose centre a border runs through, and a ray that meets no high-poly writes nothing.
    It takes its neighbour's value like the margin does, not the white the image started with.
    ``values`` and ``island`` are changed in place: a copy of the image takes a GiB at 8192.
    """
    from .cycles_baker import extended

    baked = (island >= 0) & (values[..., 3] > 0)
    island[~baked] = -1
    values[..., :3] = clean(values[..., 0], island, rays)[..., None]
    values[..., 3] = baked
    return extended(values, margin) if baked.any() else values
