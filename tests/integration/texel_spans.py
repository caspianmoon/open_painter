"""Thin marks are drawn for the texel they land on, the same on the engine and in the CPU reference.

The faces of a cube are laid out at full, half and quarter size, one squeezed along one side and
one mirrored. A scratch is thinner than every one of those texels: it has to show as a faint line
on each, not as a row of hard dots where a texel is longer than the model's average one. Worn edges
end over a texel or more in the same way.
"""

import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import open_painter  # noqa: E402

N, SIDE, REACH = 512, 0.2, 0.02
TOLERANCE, WORST, STRAY = 3.5e-3, 1.5e-2, 6e-5  # as in worn_edges.py
# (u, v, width, height, mirrored) of each face: 0.67, 1.3, 2.7, 2, 0.67 and 0.67 metres to a tile.
CELLS = (
    (0.02, 0.02, 0.30, 0.30, False),
    (0.34, 0.02, 0.15, 0.15, False),
    (0.51, 0.02, 0.075, 0.075, False),
    (0.66, 0.02, 0.30, 0.10, False),
    (0.02, 0.34, 0.30, 0.30, True),
    (0.34, 0.34, 0.30, 0.30, False),
)


def cube(cells):
    mesh = bpy.data.meshes.new("Block")
    corners = [(x * SIDE, y * SIDE, z * SIDE) for z in (0, 1) for y in (0, 1) for x in (0, 1)]
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    mesh.from_pydata(corners, [], faces)
    mesh.uv_layers.new(name="UVMap")
    obj = bpy.data.objects.new("Block", mesh)
    bpy.context.scene.collection.objects.link(obj)
    lay_out(mesh, cells)
    return obj


def lay_out(mesh, cells):
    for polygon, (u, v, width, height, mirrored) in zip(mesh.polygons, cells):
        for loop, (du, dv) in zip(polygon.loop_indices, ((0, 0), (0, 1), (1, 1), (1, 0))):
            du = 1 - du if mirrored else du
            mesh.uv_layers.active.data[loop].uv = (u + du * width, v + dv * height)
    mesh.update()


def places(cells):
    """For each texel: its face (-1 off the mesh), metres to its edge and the length of a UV tile."""
    u, v = np.meshgrid(*[(np.arange(N, dtype=np.float32) + 0.5) / N] * 2)
    face, distance = np.full((N, N), -1), np.full((N, N), np.inf, np.float32)
    span = np.zeros((N, N), np.float32)
    for index, (u0, v0, width, height, _) in enumerate(cells):
        inside = (u >= u0) & (u <= u0 + width) & (v >= v0) & (v <= v0 + height)
        near = np.minimum(
            np.minimum(u - u0, u0 + width - u) * SIDE / width,
            np.minimum(v - v0, v0 + height - v) * SIDE / height,
        )
        face[inside], distance[inside] = index, near[inside]
        span[inside] = SIDE / min(width, height)
    return face, distance, span


def ready(scene, ts, limit=120):
    from open_painter.evaluation import shader_preview

    deadline = perf_counter() + limit
    while perf_counter() < deadline:
        shader_preview.tick(scene, ts)
        info = shader_preview.diagnostics(scene, ts)
        assert not info["error"], info
        if shader_preview.current(scene, ts):
            return
    raise AssertionError(shader_preview.diagnostics(scene, ts))


def engine(ts):
    import gpu

    image = next(o.image for o in ts.outputs if o.channel == "ROUGHNESS")
    return np.array(gpu.texture.from_image(image).read(), np.float32).reshape(N, N, -1)[..., 0]


def reference(ts, layer):
    from open_painter.evaluation.mask_eval import evaluate_masks

    return evaluate_masks(ts, layer, N, 0, N, {}, {})


def main():
    open_painter.register()
    from open_painter.core import image_manager as images
    from open_painter.core import layer_stack as stack
    from open_painter.core import material_manager
    from open_painter.core import texture_set_manager as sets
    from open_painter.evaluation import dependencies
    from open_painter.evaluation.engine import runtime
    from open_painter.native_bridge import lifecycle
    from open_painter.painting import projection
    from open_painter.utils.ids import new_id

    runtime.PRECISE = True
    scene = bpy.context.scene
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    obj = cube(CELLS)
    bpy.context.view_layer.objects.active = obj
    bpy.context.view_layer.update()
    ts = sets.create(scene, "Parts", N)
    sets.assign(scene, ts, obj)
    ts.preview_backend = "LIVE"
    face, distance, span = places(CELLS)

    # 1. Each texel's own size, from the native library and without it.
    found = projection.spans(ts, N)
    np.testing.assert_allclose(found[face >= 0], span[face >= 0], rtol=1e-5)
    assert not found[face < 0].any() and found.dtype == np.float32
    with patch.object(lifecycle, "cpu_library", return_value=None):
        np.testing.assert_array_equal(projection.spans(ts, N), found)
    held = {}
    assert projection.spans(ts, N, held) is projection.spans(ts, N, held), "measured twice"
    # The engine takes them beside the positions, from one look at the meshes.
    beside = np.zeros((N, N), np.float32)
    projection.geometry(ts, N, span=beside)
    np.testing.assert_array_equal(beside, found)

    def fill(name, value, mask=None):
        identifier = stack.add(ts, "FILL", name).id
        layer = next(item for item in ts.layers if item.id == identifier)
        for prop in layer.channels:
            prop.enabled = prop.channel == "ROUGHNESS"
        stack.channel_for(layer, "ROUGHNESS").value = value
        if mask:
            added = layer.masks.add()
            added.id, added.name = new_id(), "Marks"
            for field, setting in mask.items():
                setattr(added, field, setting)
        return identifier

    fill("Coat", 0.0)
    marks = fill(
        "Marks",
        1.0,
        dict(
            source="PROCEDURAL",
            procedural="FINE_SCRATCHES",
            projection="TRIPLANAR",
            noise_scale=18.0,
            seed=5,
            triplanar_hardness=8.0,
        ),
    )
    material_manager.repair(ts)

    def marked():
        layer = next(item for item in ts.layers if item.id == marks)
        return layer, layer.masks[0]

    def same(label, where):
        ready(scene, ts)
        got, expected = engine(ts), reference(ts, marked()[0])
        error = np.abs(got - expected)[where]
        typical, stray = float(np.quantile(error, 0.999)), int((error > WORST).sum())
        assert typical <= TOLERANCE and stray <= max(2, STRAY * error.size), (
            f"{label}: engine differs from the CPU by {typical:.2e}, {stray} texels by more than {WORST}"
        )
        print("SAME", label, f"{typical:.1e} {stray}", flush=True)
        return expected

    # 2. The widest scratch is 0.0256 of a cell, and shows at that share of 1.4 texels.
    for kind, turn in (("FINE_SCRATCHES", (1.0, 1.0)), ("DRAG_SCRATCHES", (1.0, 2.0))):
        mask = marked()[1]
        mask.procedural, mask.scale = kind, turn  # what stretches a pattern shrinks its texels
        drawn, strongest = same(kind, face >= 0), []
        for index in range(len(CELLS)):
            texel = float(span[face == index][0]) / N * 18.0 * max(turn)
            strongest.append(float(drawn[face == index].max()) / min(0.0256 / (1.4 * texel), 1))
        print("STRONGEST", kind, [round(value, 2) for value in strongest], flush=True)
        assert max(strongest) < 1.02, "dots of full strength, not faint lines"
        assert max(strongest[1:4]) > 0.4, "nothing is drawn where texels are long"
    marked()[1].scale = (1.0, 1.0)

    # 3. Worn edges: a chip ends over the texel it ends in, short or long.
    mask = marked()[1]
    mask.source, mask.generator, mask.projection = "GENERATOR", "WORN_EDGES", "UV"
    mask.amount, mask.contrast, mask.noise_strength, mask.noise_scale = 0.4, 7.0, 1.0, 60.0
    for kind, reach in (
        ("CURVATURE_THIN", 0.5),
        ("CURVATURE", 1.0),
        ("CURVATURE_WIDE", 2.0),
        ("CURVATURE_XWIDE", 4.0),
    ):
        turned = np.sin(np.pi / 4 * np.clip(1 - distance / (REACH * reach), 0, 1))
        rgba = np.ones((N, N, 4), np.float32)
        rgba[..., :3] = (turned**3 * (turned * (turned * 6 - 15) + 10))[..., None]
        entry = ts.baked_maps.add()
        entry.kind, entry.image = kind, images.create(kind, N)
        images.write(entry.image, rgba)
    ts.bake.mean_curvature_distance = REACH
    stack.invalidate(ts)
    worn = same("worn edges", face >= 0)
    between = [
        float(
            ((worn > 0.05) & (worn < 0.95))[face == index].sum()
            / (worn > 0.05)[face == index].sum()
        )
        for index in (0, 2)
    ]
    print("BORDERS", [round(value, 2) for value in between], flush=True)
    assert between[1] > 1.5 * between[0], "a chip on long texels ends like one on short ones"

    # 4. Another layout: both sides measure again.
    mask = marked()[1]
    mask.source, mask.projection, mask.noise_scale = "PROCEDURAL", "TRIPLANAR", 18.0
    before = same("before", face >= 0)
    half = [(u, v, w / 2, h / 2, mirrored) for u, v, w, h, mirrored in CELLS]
    lay_out(obj.data, half)
    bpy.context.view_layer.update()
    dependencies.refresh(scene)
    face, distance, span = places(half)
    np.testing.assert_allclose(projection.spans(ts, N)[face >= 0], span[face >= 0], rtol=1e-5)
    after = same("laid out anew", face >= 0)
    assert after[face == 0].max() < 0.75 * before[places(CELLS)[0] == 0].max(), (
        "drawn for the old texels"
    )

    # 5. A set without a mesh has no surface to measure: nothing fails, the pattern stays.
    empty = sets.create(scene, "Nothing", N)
    assert not projection.spans(empty, N).any()
    print("TEXEL_SPANS_PASS", flush=True)


main()
