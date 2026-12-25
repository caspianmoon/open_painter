"""Worn Edges: uneven wear on a real mesh, the same on the engine and in the CPU reference.

A cube whose six faces are six UV islands carries analytic edge maps (what the bake stores
beside a right-angled edge), so every texel's distance to its edge is known. The generator has
to leave stretches of an edge alone, continue a chip from one face onto the next although the
two lie apart in the texture, keep its size in metres, and follow the mesh; the engine has to
agree with ``generators.base`` through all of it, also when the native library was built before
the pattern existed. Inner corners, where the baked occlusion closes, stay whole.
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

N = 512
# The engine samples the edge maps as half floats (steps of 5e-4 near 1) and a chip's border
# multiplies them by twice the contrast, 12 here. A few texels sit on both borders at once, and
# one that lies on the line between two flakes may fall to either: STRAY of a hundred thousand.
TOLERANCE, WORST, STRAY = 3.5e-3, 1.5e-2, 4e-5
SIDE, REACH = 0.2, 0.02  # metres: a 20 cm cube whose edge maps reach 2 cm


def cube(name):
    """A cube of SIDE metres, one UV cell per face (3 x 2), and (face, u, v, metres to the edge)."""
    mesh = bpy.data.meshes.new(name)
    corners = [(x * SIDE, y * SIDE, z * SIDE) for z in (0, 1) for y in (0, 1) for x in (0, 1)]
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    mesh.from_pydata(corners, [], faces)
    layer = mesh.uv_layers.new(name="UVMap")
    size, gap = 0.30, 0.02
    cells = []
    for index, polygon in enumerate(mesh.polygons):
        u0, v0 = gap + (index % 3) * (size + gap), gap + (index // 3) * (size + gap)
        cells.append((u0, v0))
        for loop, (du, dv) in zip(polygon.loop_indices, ((0, 0), (0, 1), (1, 1), (1, 0))):
            layer.data[loop].uv = (u0 + du * size, v0 + dv * size)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj, cells, size


def edge_maps(ts, cells, size):
    from open_painter.core import image_manager as images

    axis = (np.arange(N, dtype=np.float32) + 0.5) / N
    u, v = np.meshgrid(axis, axis)
    distance, covered = np.full((N, N), np.inf, np.float32), np.zeros((N, N), bool)
    for u0, v0 in cells:
        inside = (u >= u0) & (u <= u0 + size) & (v >= v0) & (v <= v0 + size)
        near = np.minimum(np.minimum(u - u0, u0 + size - u), np.minimum(v - v0, v0 + size - v)) * (
            SIDE / size
        )
        distance[inside], covered = near[inside], covered | inside
    for kind, reach in (
        ("CURVATURE_THIN", 0.5),
        ("CURVATURE", 1.0),
        ("CURVATURE_WIDE", 2.0),
        ("CURVATURE_XWIDE", 4.0),
    ):
        turned = np.sin(np.pi / 4 * np.clip(1 - distance / (REACH * reach), 0, 1))
        value = turned**3 * (turned * (turned * 6 - 15) + 10)
        rgba = np.ones((N, N, 4), np.float32)
        rgba[..., :3] = np.where(covered, value, 0)[..., None]
        entry = ts.baked_maps.add()
        entry.kind, entry.image = kind, images.create(kind, N)
        images.write(entry.image, rgba)
    return distance, covered


def occlusion_map(ts, cells, size):
    """Occlusion that opens from 0 at the foot of every face to 1 at its head."""
    from open_painter.core import image_manager as images

    axis = (np.arange(N, dtype=np.float32) + 0.5) / N
    u, v = np.meshgrid(axis, axis)
    value = np.ones((N, N), np.float32)
    for u0, v0 in cells:
        inside = (u >= u0) & (u <= u0 + size) & (v >= v0) & (v <= v0 + size)
        value[inside] = ((v - v0) / size)[inside]
    value = np.round(value * 256) / 256  # steps a half float holds exactly
    rgba = np.ones((N, N, 4), np.float32)
    rgba[..., :3] = value[..., None]
    entry = ts.baked_maps.add()
    entry.kind, entry.image = "AO", images.create("AO", N)
    images.write(entry.image, rgba)
    return value


def ready(scene, ts, limit=120):
    from open_painter.evaluation import shader_preview

    deadline = perf_counter() + limit
    while perf_counter() < deadline:
        shader_preview.tick(scene, ts)
        info = shader_preview.diagnostics(scene, ts)
        assert not info["error"], info
        if shader_preview.current(scene, ts):
            return info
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
    from open_painter.evaluation import dependencies, physical, shader_preview
    from open_painter.evaluation.engine import runtime
    from open_painter.export import padding
    from open_painter.utils.ids import new_id

    runtime.PRECISE = True
    scene = bpy.context.scene
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    obj, cells, size = cube("Block")
    bpy.context.view_layer.objects.active = obj
    bpy.context.view_layer.update()
    ts = sets.create(scene, "Worn", N)
    sets.assign(scene, ts, obj)
    distance, _ = edge_maps(ts, cells, size)
    ts.preview_backend = "LIVE"

    def fill(name, value, masked):
        identifier = stack.add(ts, "FILL", name).id
        layer = next(item for item in ts.layers if item.id == identifier)
        for prop in layer.channels:
            prop.enabled = prop.channel == "ROUGHNESS"
        stack.channel_for(layer, "ROUGHNESS").value = value
        if masked:
            mask = layer.masks.add()
            mask.id, mask.name, mask.source, mask.generator = (
                new_id(),
                "Wear",
                "GENERATOR",
                "WORN_EDGES",
            )
            mask.amount, mask.contrast, mask.noise_strength, mask.noise_scale, mask.seed = (
                0.3,
                6.0,
                1.0,
                60.0,
                17,
            )
        return identifier

    fill("Coat", 0.0, False)
    wear_id = fill("Bare", 1.0, True)
    material_manager.repair(ts)

    def wear():
        layer = next(item for item in ts.layers if item.id == wear_id)
        return layer, layer.masks[0]

    covered = padding.ownership(ts, N).covered

    def same(label, least=0.9):
        info = ready(scene, ts)
        got, expected = engine(ts), reference(ts, wear()[0])
        error = np.abs(got - expected)[covered]
        typical, stray = float(np.quantile(error, 0.999)), int((error > WORST).sum())
        assert typical <= TOLERANCE and stray <= STRAY * error.size, (
            f"{label}: engine differs from the CPU by {typical:.2e}, {stray} texels by more than {WORST}"
        )
        print("SAME", label, f"{typical:.1e} {stray}", flush=True)
        assert expected[covered].max() > least, (
            f"{label}: nothing is worn, at most {expected[covered].max():.2f}"
        )
        return info, expected

    # 1. Edges only, and not all of them: some stretches stay whole, others go deep.
    _, worn = same("baked edges")
    flat = covered & (distance > REACH * 1.02)
    crest = covered & (distance < REACH * 0.08)
    assert not worn[flat].any(), "wear left the edges"
    share = float((worn[crest] > 0.5).mean())
    assert 0.15 < share < 0.7, f"{share:.0%} of the crest is worn at amount .3"
    assert (worn[crest] < 0.02).mean() > 0.2, "no stretch of an edge survived"
    # The border is a chip's, not a gradient: few texels lie between coat and metal.
    band = covered & (distance < REACH)
    assert ((worn > 0.1) & (worn < 0.9))[band].mean() < 0.12, "the wear fades out instead of ending"

    # 2. A chip goes on over the edge: the two faces meeting there lie apart in the texture.
    from open_painter.painting.projection import geometry

    positions = geometry(ts, N)[0]
    texel = SIDE / size / N
    x = np.linspace(0.06, 0.94, 150)

    def on_edge(values):
        """Places along the edge y = z = 0, read from the bottom face and from the front face."""
        result = []
        for axis in (
            1,
            2,
        ):  # how far a texel lies from the edge: along y on the bottom, along z on the front
            other = 3 - axis
            rows, cols = np.nonzero(
                covered
                & (np.abs(positions[..., other]) < 1e-6)
                & (positions[..., axis] > 0)
                & (positions[..., axis] < 1.01 * texel)
            )
            order = np.argsort(positions[rows, cols, 0])
            result.append(
                np.interp(x * SIDE, positions[rows, cols, 0][order], values[rows, cols][order])
            )
        return result

    def agreement(values):
        a, b = on_edge(values)
        return float(np.corrcoef(a, b)[0, 1])

    continues = agreement(worn)
    layer, mask = wear()
    mask.generator = "EDGE_WEAR"
    mask.noise_strength = 1.0
    parted = agreement(reference(ts, layer))
    mask.generator = "WORN_EDGES"
    # The two rows of texels lie a millimetre apart, and the finest flakes are four across.
    assert continues > 0.5 and abs(parted) < 0.25, (continues, parted)

    # 3. Nothing rubs an inner corner: where the baked occlusion closes, the wear gives out.
    open_to = occlusion_map(ts, cells, size)
    stack.invalidate(ts)
    _, kept = same("sheltered")
    inner, outer = covered & (open_to < 0.5), covered & (open_to > 0.86)
    assert worn[inner].max() > 0.9 and not kept[inner].any(), "wear in an inner corner"
    assert np.array_equal(kept[outer], worn[outer]), "occlusion took wear from an open edge"
    ts.baked_maps.remove(len(ts.baked_maps) - 1)
    stack.invalidate(ts)

    # 4. Sliders are uniforms: nothing is rebuilt, and the result still matches.
    same("back to worn edges")
    before = shader_preview.ensure(scene, ts)
    for field, value in (
        ("amount", 0.6),
        ("contrast", 3.2),
        ("contrast", 2.0),
        ("noise_strength", 0.5),
        ("noise_scale", 110.0),
        ("edge_width", 0.6),
        ("edge_size", 1.7),
        ("seed", 90210),
    ):
        setattr(wear()[1], field, value)
        same(f"{field} {value:g}")
    assert shader_preview.ensure(scene, ts) is before, "a slider rebuilt the graph"
    more = float((reference(ts, wear()[0])[crest] > 0.5).mean())
    assert more > share, (share, more)

    # 5. A size in metres, on this mesh and after it grows.
    layer, mask = wear()
    mask.feature_size, mask.units = 0.004, "PHYSICAL"
    same("4 mm chips")

    def cells_per_metre():
        graph = shader_preview.ensure(scene, ts)
        return [b.value for b in graph.bindings.values() if type(b).__name__ == "SurfaceCells"]

    assert np.allclose(cells_per_metre(), 250, rtol=1e-3), cells_per_metre()
    small = reference(ts, wear()[0])
    for vertex in obj.data.vertices:
        vertex.co *= 3
    obj.data.update()
    bpy.context.view_layer.update()
    dependencies.refresh(scene)
    same("a mesh three times the size")
    assert np.allclose(cells_per_metre(), 250, rtol=1e-3), cells_per_metre()
    assert np.isclose(wear()[1].noise_scale, 3 * SIDE / size / 0.004, rtol=1e-3), wear()[
        1
    ].noise_scale
    assert np.abs(reference(ts, wear()[0]) - small)[band].mean() > 0.05, (
        "the larger mesh kept the same chips"
    )

    # 6. Moving it reads other places, like a triplanar pattern does, on both sides.
    held = reference(ts, wear()[0])
    obj.location.x += 0.37
    bpy.context.view_layer.update()
    dependencies.refresh(scene)
    same("moved")
    assert np.abs(reference(ts, wear()[0]) - held)[band].mean() > 0.05

    # 7. Live edges need no maps.
    layer, mask = wear()
    mask.influence.kind, mask.influence.mode = "EDGE", "LIVE"
    mask.influence.distance, mask.influence.resolution = 0.06, str(N)
    mask.edge_source, mask.units, mask.noise_scale, mask.edge_width = "LIVE", "TEXTURE", 60.0, 1.0
    mask.amount, mask.contrast, mask.noise_strength = 0.3, 6.0, 1.0
    same("live edges")
    before = shader_preview.ensure(scene, ts)
    for reach in (0.02, 0.11):  # the flakes' borders are as sharp as the band is wide
        wear()[1].influence.distance = reach
        same(f"live edges {reach:g} m wide")
    assert shader_preview.ensure(scene, ts) is before, "the distance rebuilt the graph"
    wear()[1].edge_source = "BAKED"

    # 8. Painted relief wears too (Micro Height).
    relief_id = fill("Stamp", 0.5, False)
    relief = next(item for item in ts.layers if item.id == relief_id)
    for prop in relief.channels:
        prop.enabled = prop.channel == "HEIGHT"
    raised = np.ones((N, N, 4), np.float32)
    axis = (np.arange(N) + 0.5) / N
    raised[..., :3] = np.where(
        (np.hypot(*(np.meshgrid(axis, axis)[k] - (0.17, 0.17)[k] for k in (0, 1))) < 0.06), 0.8, 0.5
    )[..., None]
    stack.channel_for(relief, "HEIGHT").image = images.create("Stamp", N)
    images.write(stack.channel_for(relief, "HEIGHT").image, raised)
    relief.publish_output = True
    index = next(i for i, item in enumerate(ts.layers) if item.id == relief_id)
    ts.layers.move(index, 0)
    stack.invalidate(ts)
    _, plain = same("without the relief")
    layer, mask = wear()
    mask.detail_height_anchor, mask.amount = relief_id + ":out", 0.8
    _, stamped = same("micro height")
    ring = covered & (distance > REACH * 3.2)
    assert stamped[ring].max() > 0.5 and not plain[ring].any(), "the stamp did not wear"
    wear()[1].detail_height_anchor = ""

    # 9. A library built before the pattern existed: that unit takes the Python compiler.
    expected = same("the native compiler")[1]
    from open_painter.native_bridge import compiler
    from open_painter.native_bridge.lifecycle import active_library

    if active_library() is not None:
        known = compiler.knows
        with patch.object(
            compiler,
            "knows",
            side_effect=lambda lib, kind: not kind.startswith("WEAR_") and known(lib, kind),
        ):
            stack.invalidate(ts)
            wear()[0].masks[
                0
            ].generator = "EDGE_WEAR"  # another structure, so the unit is compiled again
            ready(scene, ts)
            wear()[0].masks[0].generator = "WORN_EDGES"
            same("an older library")
        assert (np.abs(engine(ts) - expected)[covered] > WORST).mean() <= STRAY
    # 10. Scratches are far thinner than a texel here, so what is drawn depends on its size.
    layer, mask = wear()
    mask.source, mask.procedural, mask.black, mask.white, mask.triplanar_hardness = (
        "PROCEDURAL",
        "FINE_SCRATCHES",
        0.0,
        0.5,
        8.0,
    )
    faint = {}
    for projection, cells in (("TRIPLANAR", 18.0), ("UV", 25.0)):  # to a metre, to a tile
        mask.projection, mask.scale, mask.noise_scale = projection, (1.0, 1.0), cells
        _, drawn = same("scratches " + projection, 0.2)
        faint[projection] = float(
            ((drawn > 0.02) & (drawn < 0.25))[covered].mean()
            / max((drawn > 0.25)[covered].mean(), 1e-9)
        )
        print(
            "FAINT",
            projection,
            round(faint[projection], 1),
            "to one, at most",
            round(float(drawn[covered].max()), 2),
            flush=True,
        )
    assert min(faint.values()) > 3, faint
    mask.projection, mask.feature_size, mask.units = "TRIPLANAR", 0.05, "PHYSICAL"
    same("scratches 5 cm to a cell", 0.2)
    assert physical.density(ts) > 0

    # 11. A sprayed coat: its primer breaks off inside the paint's chips, never outside them, and a ring of it is left.
    from open_painter.smart_materials import catalog, composer

    ts.layers.clear()
    ts.active_layer = 0
    coats = catalog.sprayed("Paint", (0.1, 0.2, 0.3), 0.4, chips=0.24, primer=(0.2, 0.2, 0.2))
    folder = composer.apply_document(
        ts, {"layers": [catalog.layer("Steel", catalog.STEEL, 0.5, 1), *coats]}, "Sprayed"
    )
    named = {item.name: item for item in ts.layers if item.parent_id == folder.id}
    assert named["Paint"].masks[0].seed == named["Primer"].masks[0].seed
    lost, bare = (1 - reference(ts, named[name]) for name in ("Paint", "Primer"))
    assert np.all(bare <= lost + 1e-6), "bare metal outside the chips of the paint"
    parts = [float(values[covered & (distance < REACH)].mean()) for values in (lost, bare)]
    assert 0.02 < parts[1] < 0.9 * parts[0], parts
    print("PRIMER RING", [round(value, 3) for value in parts], flush=True)
    print(
        "WORN_EDGES_PASS",
        f"crest worn {share:.0%} at .3, {more:.0%} at .6;",
        f"across the seam {continues:.2f} (even line {parted:.2f})",
        flush=True,
    )


main()
