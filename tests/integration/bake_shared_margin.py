"""Parts that share one bake image keep their own texels: no part's margin lands on its neighbour."""

import sys
from pathlib import Path
from unittest.mock import patch

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import open_painter
from open_painter.baking import cycles_baker, occlusion
from open_painter.core import image_manager as images
from open_painter.core import texture_set_manager as sets

SIDE = 512
MARGIN = 8
# Two islands 2.6 texels apart at 512, the way a tightly packed atlas places the parts of an assembly.
OPEN = (0.10, 0.48)  # u range of the part under an open sky: its occlusion bakes white
SHUT = (0.485, 0.86)  # u range of the part under a lid: its occlusion bakes black
V = (0.20, 0.80)


def quad(name, x, half, z, u, v=V, down=False):
    mesh = bpy.data.meshes.new(name)
    corners = [(x - half, -half, z), (x + half, -half, z), (x + half, half, z), (x - half, half, z)]
    mesh.from_pydata(corners, [], [(3, 2, 1, 0) if down else (0, 1, 2, 3)])
    layer = mesh.uv_layers.new(name="Bake UV")
    for loop in mesh.loops:
        cx, cy, _ = corners[loop.vertex_index]
        layer.data[loop.index].uv = (
            u[0] + (cx - x + half) / (2 * half) * (u[1] - u[0]),
            v[0] + (cy + half) / (2 * half) * (v[1] - v[0]),
        )
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def texture_set(name, objects):
    ts = sets.create(bpy.context.scene, name, SIDE)
    for obj in objects:
        sets.assign(bpy.context.scene, ts, obj)
    ts.bake.samples = 16
    ts.bake.device = "CPU"
    ts.bake.margin = MARGIN
    ts.bake.ao_scope = "SET"
    ts.bake.ao_distance = 1.0
    return ts


def bake(ts, kind="AO"):
    bpy.context.view_layer.update()
    before = set(bpy.data.images)
    if kind == "AO":
        result = cycles_baker.bake(bpy.context, ts, kind)
    else:
        result = cycles_baker.bake_curvature_reach(bpy.context, ts, kind, 0.05)
    try:
        values = images.pixels(result).copy()
        assert values.shape == (SIDE, SIDE, 4) and np.isfinite(values).all()
        return values
    finally:
        bpy.data.images.remove(result)
        assert set(bpy.data.images) == before, "a bake left an image behind"


def texels(u, v=V):
    """Columns and rows whose centres lie inside the island."""
    cols = slice(int(np.ceil(u[0] * SIDE - 0.5)), int(np.floor(u[1] * SIDE - 0.5)) + 1)
    rows = slice(int(np.ceil(v[0] * SIDE - 0.5)), int(np.floor(v[1] * SIDE - 0.5)) + 1)
    return rows, cols


open_painter.register()
scene = bpy.context.scene
for obj in list(scene.objects):
    bpy.data.objects.remove(obj, do_unlink=True)

open_part = quad("Open", 0.0, 1.0, 0.0, OPEN)
shut_part = quad("Shut", 10.0, 1.0, 0.0, SHUT)
# The lid is a part of the set too (set-scope occlusion), with an island of its own far from both.
lid = quad("Lid", 10.0, 4.0, 0.02, (0.05, 0.15), v=(0.90, 0.97), down=True)

ts = texture_set("Shared", [open_part, shut_part, lid])
ao = bake(ts)
open_rows, open_cols = texels(OPEN)
shut_rows, shut_cols = texels(SHUT)
# 1. Every texel a part owns holds that part's bake, to the island's last column.
assert ao[open_rows, open_cols, :3].min() > 0.9, (
    "the open part lost texels",
    float(ao[open_rows, open_cols, 0].min()),
)
assert ao[shut_rows, shut_cols, :3].max() < 0.1, (
    "the shut part lost texels",
    float(ao[shut_rows, shut_cols, 0].max()),
)
# 2. The image is extended once, from the nearest baked texel: the shut part's margin is dark
#    for MARGIN texels on its free sides and the neutral white starts right after it.
right = shut_cols.stop
assert ao[shut_rows, right : right + MARGIN, :3].max() < 0.1, float(
    ao[shut_rows, right : right + MARGIN, 0].max()
)
assert ao[shut_rows, right + MARGIN + 1 :, :3].min() == 1.0, float(
    ao[shut_rows, right + MARGIN + 1 :, 0].min()
)
above = shut_rows.stop
assert ao[above : above + MARGIN, shut_cols, :3].max() < 0.1
assert ao[above + MARGIN + 1 : above + MARGIN + 4, shut_cols, :3].min() == 1.0
# Between the two islands every texel takes its nearer neighbour: none is left neutral-on-dark
# or dark-on-white by a part that knew nothing of the other.
gap = ao[shut_rows, open_cols.stop : shut_cols.start, 0]
assert gap.shape[1] == 2 and ((gap > 0.9) | (gap < 0.1)).all(), gap[0]
assert (gap[:, 0] > 0.9).all() and (gap[:, -1] < 0.1).all(), gap[0]
# 3. The finished map is opaque everywhere, as a one-part bake is.
assert (ao[..., 3] == 1.0).all(), float(ao[..., 3].min())

# 4. Supersampled: the extension happens before the reduction, so an island's border texels
#    average their own margin and not the neutral color.
ts.bake.supersample = "2"
fine = bake(ts)
ts.bake.supersample = "1"
assert fine[open_rows, open_cols, :3].min() > 0.9 and fine[shut_rows, shut_cols, :3].max() < 0.1, (
    float(fine[open_rows, open_cols, 0].min()),
    float(fine[shut_rows, shut_cols, 0].max()),
)
assert fine[shut_rows, right : right + MARGIN - 1, :3].max() < 0.1 and (fine[..., 3] == 1.0).all()

# 5. No margin asked: nothing is extended, and the empty texels are the neutral color.
ts.bake.margin = 0
bare = bake(ts)
assert bare[shut_rows, shut_cols, :3].max() < 0.1 and bare[shut_rows, right + 1 :, :3].min() == 1.0
assert (bare[..., 3] == 1.0).all()

# 6. A margin wider than the exact search reaches fills the image instead of failing.
ts.bake.margin = 128
wide = bake(ts)
ts.bake.margin = MARGIN
assert wide[open_rows, open_cols, :3].min() > 0.9 and wide[shut_rows, shut_cols, :3].max() < 0.1
assert wide[shut_rows, right:, :3].max() < 0.1 and (wide[..., 3] == 1.0).all()

# 7. The other Cycles maps take the same path: a flat part's edge map is one value to its border
#    and into its margin.
edge = bake(ts, "CURVATURE")
flat = float(edge[shut_rows, shut_cols, 0].mean())
assert np.ptp(edge[shut_rows, shut_cols, 0]) < 0.02 and np.ptp(edge[open_rows, open_cols, 0]) < 0.02
assert (
    np.abs(edge[shut_rows, right : right + MARGIN, 0] - flat).max() < 0.02
    and (edge[..., 3] == 1.0).all()
)

# 8. A part alone on its image keeps Blender's own margin and an opaque image.
one = bake(texture_set("Alone", [quad("Alone", 30.0, 1.0, 0.0, OPEN)]))
assert one[open_rows, open_cols, :3].min() > 0.9 and (one[..., 3] == 1.0).all()

# 9. Occlusion of a few rays a texel is grain. A bake loses it and comes closer to one of many rays,
#    also where the shade changes across the part, and its neighbour keeps its own values.
floor = quad("Floor", 50.0, 1.0, 0.0, OPEN)
half = texture_set("Half covered", [floor, quad("Awning", 49.0, 1.0, 0.3, SHUT, down=True)])


def shade(rays, cleaned):
    half.bake.samples = rays
    if cleaned:
        return bake(half)[open_rows, open_cols, 0]
    with patch.object(occlusion, "clean", side_effect=lambda values, island, rays: values[...]):
        return bake(half)[open_rows, open_cols, 0]


truth, grainy, smooth = shade(256, False), shade(8, False), shade(8, True)
assert np.ptp(truth[:, 4:-4].mean(0)) > 0.3, "the floor has no shade to keep"
assert len(np.unique(grainy.round(4))) <= 9 < len(np.unique(smooth.round(4)))
error = {
    name: float(np.sqrt(np.mean((values - truth) ** 2)))
    for name, values in (("grainy", grainy), ("smooth", smooth))
}
assert error["smooth"] < 0.4 * error["grainy"], error

# Islands whose borders run through texel centres: Cycles leaves such texels out where the
# add-on's own raster counts them in. They take the shade beside them, not the white the image
# started with, and pass none of it on to the margin.


def centre(texel):
    return (texel + 0.5) / SIDE


sky = quad("Edge sky", 60.0, 3.0, 0.0, (centre(20), centre(200)), (centre(60), centre(400)))
lid = quad("Edge lid", 60.0, 1.0, 0.0, (centre(240), centre(440)), (centre(60), centre(400)))
lid.location.z = -0.02
slanted = quad("Edge slanted", 70.0, 1.0, 0.0, (0, 1))
for loop, (x, y) in zip(slanted.data.loops, ((480, 200), (504, 224), (480, 248), (456, 224))):
    slanted.data.uv_layers[0].data[loop.index].uv = (x / SIDE, y / SIDE)
awning = quad(
    "Edge awning", 70.0, 1.5, 0.02, (centre(20), centre(60)), (centre(440), centre(480)), down=True
)
borders = bake(texture_set("Borders", [sky, lid, slanted, awning]))[..., 0]
stray = {
    name: float(borders[rows, columns].max())
    for name, rows, columns in (
        ("across", slice(61, 400), slice(240 - MARGIN + 1, 440 + MARGIN)),
        ("along", slice(60 - MARGIN + 1, 400 + MARGIN), slice(241, 440)),
        ("slanted", slice(200, 249), slice(476, 485)),
    )
}
assert max(stray.values()) < 0.1, stray

print(
    "BAKE_SHARED_MARGIN_STATS",
    {
        "stray": stray,
        "grain": {name: round(value, 4) for name, value in error.items()},
        "open_min": float(ao[open_rows, open_cols, 0].min()),
        "shut_max": float(ao[shut_rows, shut_cols, 0].max()),
        "gap": [round(float(v), 3) for v in gap[0]],
    },
    flush=True,
)
open_painter.unregister()
print("BAKE_SHARED_MARGIN_PASS", flush=True)
