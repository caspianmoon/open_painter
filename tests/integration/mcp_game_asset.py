"""The assistant's tools on a file laid out as game assets are: the mesh to texture in a shown
collection, and its high-poly source, a lower level of detail and a collision hull hidden in
collections of their own, in the same place. Dispatched as the bridge does. No network.

The hidden meshes are made hidden, as an export script makes them: Blender never evaluated
them, so their world matrix is still the identity however they are placed.
"""

import faulthandler
import sys
import tempfile
import traceback
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import open_painter
from open_painter.core import texture_set_manager as sets
from open_painter.studio import bridge, output_tools, workshop
from open_painter.studio import session as sessions

PLACE = (1.5, 0.5, 0.6)
TOP = (0.02, 0.52, 0.46, 0.96)  # the top face's UV rectangle: left, bottom, right, top
# The relief panel on a block's top face: half the width of the square its sloping sides start
# from, half the panel's own, and how much longer than the panel's height a bake ray is on its
# way to the panel's corners. The ray leans there with the cube's corner normals.
RING = 0.5 - 0.18 / 2**0.5
PANEL = 0.9 * RING
LEAN = (1 + 2 * (2 * PANEL) ** 2) ** 0.5


class Line:
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)

    def poll(self):
        return []

    def close(self):
        pass


counter = 0


def call(tool, **args):
    global counter
    counter += 1
    result = bridge.dispatch({"id": f"{counter:032x}", "tool": tool, "args": args})
    if result is None:
        for _ in range(100_000):
            bridge.advance()
            if bridge.job is None:
                break
        result = bridge.connection.sent[-1]["result"]
    return result


def ok(tool, **args):
    result = call(tool, **args)
    assert "error" not in result, (tool, result["error"])
    return result


def refused(text, tool, **args):
    result = call(tool, **args)
    assert text.lower() in result.get("error", "").lower(), (tool, result)


def collection(name, hidden):
    made = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(made)
    made.hide_viewport = made.hide_render = hidden
    return made


def block(name, home, *, grow=1.0, relief=0.0, color=None, uv=True, place=PLACE, scale=(1, 1, 1)):
    """A unit cube around its own origin, put at ``place`` by its object transform and brought
    to that size by an object scale of ``scale``."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0 * grow)
    if relief:
        # A panel on the top face, cut below the game mesh's surface or raised above it, with
        # sloping sides: what a bake from this mesh must find. Rays that stop at the surface
        # leave a pocket flat, and rays that start below a raised panel's top lose its sides.
        top = max(bm.faces, key=lambda face: face.calc_center_median().z)
        bmesh.ops.inset_region(bm, faces=[top], thickness=0.18)
        panel = bmesh.ops.extrude_discrete_faces(bm, faces=[top])["faces"][0]
        for vertex in panel.verts:
            vertex.co.z += relief
            vertex.co.x *= 0.9
            vertex.co.y *= 0.9
    bm.normal_update()
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    if uv:
        layer = mesh.uv_layers.new(name="UVMap")
        for polygon in mesh.polygons:
            # One square per side; the top face (normal +Z) takes TOP.
            if polygon.normal.z > 0.9:
                left, bottom, right, top_edge = TOP
            else:
                column = polygon.index % 4
                row = 0 if abs(polygon.normal.z) < 0.5 else 1
                left, bottom = 0.52 + 0.12 * column, 0.02 + 0.4 * row
                right, top_edge = left + 0.1, bottom + 0.1
            center = polygon.center
            for corner in polygon.loop_indices:
                co = mesh.vertices[mesh.loops[corner].vertex_index].co
                axis = max(range(3), key=lambda i: abs(polygon.normal[i]))
                a, b = [i for i in range(3) if i != axis]
                u = (co[a] - center[a]) / grow + 0.5
                v = (co[b] - center[b]) / grow + 0.5
                layer.data[corner].uv = (
                    left + u * (right - left),
                    bottom + v * (top_edge - bottom),
                )
    if color:
        material = bpy.data.materials.new(name + " glow")
        material.use_nodes = True
        nodes = material.node_tree.nodes
        nodes.clear()
        shader = nodes.new("ShaderNodeEmission")
        shader.inputs["Color"].default_value = (*color, 1)
        shader.inputs["Strength"].default_value = 1
        out = nodes.new("ShaderNodeOutputMaterial")
        material.node_tree.links.new(shader.outputs[0], out.inputs["Surface"])
        mesh.materials.append(material)
    mesh.transform(Matrix.Diagonal((*(1 / axis for axis in scale), 1)))
    obj = bpy.data.objects.new(name, mesh)
    home.objects.link(obj)
    obj.location = place
    obj.scale = scale
    return obj


def fixture():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    shown = collection("Crate_LOD0", False)
    low = block("Crate_LOD0", shown)
    high = block("Crate_High", collection("HighPoly", True), relief=-0.012, uv=False)
    lod = block("Crate_LOD1", collection("Crate_LOD1", True), grow=1.03, color=(1, 0, 1))
    hull = block("Crate_Col", collection("Collision", True), grow=1.05, color=(1, 0, 1), uv=False)
    spare = block("Crate_Opened", collection("Opened", True))
    bpy.context.view_layer.update()
    # The state this test is about: nothing ever placed the hidden meshes.
    for obj in (high, lod, hull, spare):
        assert np.allclose(obj.matrix_world.translation, 0), (
            obj.name,
            obj.matrix_world.translation,
        )
    assert np.allclose(low.matrix_world.translation, PLACE)
    return low, high, lod


def listing():
    seen = ok("inspect_scene")
    assert [entry["name"] for entry in seen["objects"]] == ["Crate_LOD0"], seen["objects"]
    assert seen["objects"][0]["collection"] == "Crate_LOD0" and "hidden" not in seen["objects"][0]
    groups = {entry["name"]: entry for entry in seen["collections"]}
    assert set(groups) == {"Crate_LOD0", "HighPoly", "Crate_LOD1", "Collision", "Opened"}, groups
    assert "hidden" not in groups["Crate_LOD0"] and groups["HighPoly"] == dict(
        name="HighPoly", meshes=1, hidden=True
    )
    assert "4 meshes" in seen["note"] and "sources" in seen["note"], seen["note"]
    # A hidden mesh is where its own transform puts it, not where its unmade world matrix says.
    high = ok("inspect_scene", collection="HighPoly")["objects"]
    assert (
        len(high) == 1
        and high[0]["hidden"]
        and np.allclose(high[0]["center"][:2], PLACE[:2], atol=1e-3)
    ), high
    assert "note" not in ok("inspect_scene", collection="HighPoly")
    everything = ok("inspect_scene", hidden=True)
    assert len(everything["objects"]) == 5 and "note" not in everything and "more" not in everything
    page = ok("inspect_scene", hidden=True, limit=2, offset=2)
    assert len(page["objects"]) == 2 and page["more"] == dict(offset=4, remaining=1), page
    refused("no collection named", "inspect_scene", collection="Nope")


def magenta(result):
    """The share of a picture that is the glow of a mesh the scene hides."""
    path = output_tools.ROOT / result["file"].removeprefix("~/OpenPainter/")
    image = bpy.data.images.load(str(path))
    try:
        pixels = np.empty(image.size[0] * image.size[1] * 4, np.float32)
        image.pixels.foreach_get(pixels)
    finally:
        bpy.data.images.remove(image)
    r, g, b, _ = pixels.reshape(-1, 4).T
    return float(((r - g > 0.25) & (b - g > 0.25)).mean())


def pictures(lod):
    bridge.session.grants.add("VIEWS")
    shot = dict(engine="CYCLES", samples=2, width=160, height=160, view="FRONT_RIGHT", ground=False)
    first = ok("render_view", **shot)
    assert first["left_out"] == dict(hidden_in_scene=4), first
    assert magenta(first) < 0.002, magenta(first)
    # The same picture once the artist shows the level of detail: it covers the model.
    home = bpy.data.collections["Crate_LOD1"]
    home.hide_viewport = home.hide_render = False
    covered = ok("render_view", **shot)
    assert covered["left_out"] == dict(hidden_in_scene=3) and magenta(covered) > 0.1, (
        covered,
        magenta(covered),
    )
    # A collection is left out by its name, an object by its own.
    for name in ("Crate_LOD1", lod.name):
        cleared = ok("render_view", hide=[name], **shot)
        assert cleared["left_out"] == dict(hidden_in_scene=3, named_in_hide=1), cleared
        assert magenta(cleared) < 0.002, magenta(cleared)
    home.hide_viewport = home.hide_render = True
    refused("no object or collection named", "render_view", hide=["Ghost"])
    refused("nothing is visible", "render_view", hide=["Crate_LOD0"])


def top_tilt(ts):
    """How far the baked normals over the top face lean from straight up, at most."""
    image = next(entry.image for entry in ts.baked_maps if entry.kind == "NORMAL")
    side = image.size[0]
    pixels = np.empty(side * side * 4, np.float32)
    image.pixels.foreach_get(pixels)
    left, bottom, right, top = (int(value * side) for value in TOP)
    patch = pixels.reshape(side, side, 4)[bottom + 4 : top - 4, left + 4 : right - 4, :2]
    return float(np.abs(patch - 0.5).max())


def slope(ts, relief, lean=0.05):
    """How much of the relief panel's sloping sides the baked normals over the top face show,
    against what rays that reach all of them show: about 1 then. A texel is on a side when
    its normal leans more than ``lean`` from straight up.

    The rays lean outward with the cube's corner normals, by twice their distance from the
    face's middle, so sides that rise look wider from them and sides that sink narrower.
    """
    image = next(entry.image for entry in ts.baked_maps if entry.kind == "NORMAL")
    side = image.size[0]
    pixels = np.empty(side * side * 4, np.float32)
    image.pixels.foreach_get(pixels)
    left, bottom, right, top = (int(value * side) for value in TOP)
    patch = pixels.reshape(side, side, 4)[bottom + 4 : top - 4, left + 4 : right - 4, :2]
    leaning = int((np.abs(patch - 0.5).max(axis=-1) > lean).sum())
    seen = 1 + relief * (RING + PANEL) / (RING - PANEL)
    return leaning / (4 * (RING**2 - PANEL**2) * ((TOP[2] - TOP[0]) * side) ** 2 * seen)


def shown(ts, baked):
    """A bake feeds masks only: the answer says so, and add_baked puts it under the materials."""
    assert "add_baked" in baked["next"] and "NORMAL" in baked["next"], baked
    refused(
        "already shows the baked NORMAL",
        "edit_stack",
        summary="x",
        operations=[dict(op="add_baked", id="new:a"), dict(op="add_baked", id="new:b")],
    )
    refused(
        "nothing to show",
        "edit_stack",
        summary="x",
        operations=[dict(op="add_baked", id="new:a", maps=["AO"])],
    )
    assert not len(ts.layers)
    ok(
        "edit_stack",
        summary="A material over nothing",
        operations=[
            dict(
                op="add_layer",
                id="new:paint",
                name="Paint",
                channels=dict(BASE_COLOR="#804020", ROUGHNESS=0.4),
            ),
        ],
    )
    made = ok(
        "edit_stack", summary="Show the bake", operations=[dict(op="add_baked", id="new:baked")]
    )
    assert made["new"] == ["new:baked"], made
    # Under the material that was there first, and joined to whatever the stack makes.
    layer = ts.layers[0]
    assert layer.name == "Baked mesh maps" and [item.name for item in ts.layers] == [
        "Baked mesh maps",
        "Paint",
    ]
    used = {
        prop.channel: (prop.image.name, prop.blend_mode) for prop in layer.channels if prop.enabled
    }
    assert used == dict(
        NORMAL=(next(e.image.name for e in ts.baked_maps if e.kind == "NORMAL"), "NORMAL_COMBINE")
    ), used
    refused(
        "already shows the baked NORMAL",
        "edit_stack",
        summary="x",
        operations=[dict(op="add_baked", id="new:again")],
    )
    # The finished normal channel now carries the pocket.
    seen = ok("render_view", map="NORMAL", width=256)
    assert seen["statistics"]["maximum"][0] > 0.6 and seen["statistics"]["minimum"][0] < 0.4, seen
    again = ok("bake_maps", maps=["NORMAL"], settings=dict(device="CPU", samples=1))
    assert "next" not in again, again
    ok("undo_change")
    ok("undo_change")
    assert not len(ts.layers)


def sources(ts, high):
    quick = dict(device="CPU", samples=1)
    plain = ok("bake_maps", maps=["NORMAL"], settings=quick)
    assert "baked_from" not in plain and top_tilt(ts) < 0.02, top_tilt(ts)
    refused("no mesh named", "bake_maps", maps=["NORMAL"], sources=[{"name": "Ghost"}])
    refused(
        "belongs to this texture set",
        "bake_maps",
        maps=["NORMAL"],
        sources=[{"name": "Crate_LOD0"}],
    )
    refused(
        "not a mesh of this texture set",
        "bake_maps",
        maps=["NORMAL"],
        sources=[{"name": "Crate_High", "target": "Crate_High"}],
    )
    assert not ts.bake.selected_to_active and not len(ts.bake.high_objects)
    # The source is hidden and was never placed: the bake must still find it on the model.
    assert np.allclose(high.matrix_world.translation, 0)
    baked = ok(
        "bake_maps",
        maps=["NORMAL"],
        settings=quick,
        sources=[{"name": "Crate_High", "target": "Crate_LOD0"}],
    )
    assert baked["baked_from"]["sources"] == 1 and baked["baked_from"]["maps"] == ["NORMAL"], baked
    assert ts.bake.selected_to_active and ts.bake.source_mode == "MATCHED"
    # The cage and the ray reach come from the gap between the two meshes: the source is flush
    # with the game mesh, so the cage is a hair outside it, and the rays go a little farther
    # than the pocket's corners are away.
    fitted = baked["fitted"]
    assert ts.bake.separate_cage_distance and fitted["cage_extrusion"] == 0.0005, baked
    assert baked["baked_from"]["cage"] == fitted["cage_extrusion"], baked
    assert baked["baked_from"]["reach"] == fitted["ray_distance"], baked
    detail = baked["baked_from"]["detail"]
    assert detail["outside"] == 0.0 and detail["inside_on"] == "Crate_LOD0", baked
    assert abs(detail["inside"] - 0.012 * LEAN) < 2e-6, baked
    below = fitted["ray_distance"] - fitted["cage_extrusion"]
    assert abs(below - (0.012 * LEAN * 1.15 + 0.0005)) < 2e-6 and below < 0.02, baked
    assert "warning" not in baked["baked_from"], baked
    assert top_tilt(ts) > 0.1 and abs(slope(ts, -0.012) - 1) < 0.1, (
        top_tilt(ts),
        slope(ts, -0.012),
    )
    shown(ts, baked)
    assert (
        bpy.data.collections["HighPoly"].hide_viewport
        and bpy.data.collections["HighPoly"].hide_render
    )
    # The check that estimates missed rays reads the source in the same place.
    from open_painter.baking import diagnostics

    found = diagnostics.ray_coverage(ts, samples=400)
    assert found and "0 of" in found[0].message, [issue.message for issue in found]
    # The choice stays for the next bake, a bake source is never in a picture, and an empty
    # list goes back to the set's own surface.
    again = ok("bake_maps", maps=["NORMAL"], settings=quick)
    assert again["baked_from"]["sources"] == 1 and top_tilt(ts) > 0.1
    shot = ok("render_view", engine="CYCLES", samples=1, width=128, height=128)
    assert shot["left_out"] == dict(hidden_in_scene=3, bake_sources=1), shot
    back = ok("bake_maps", maps=["NORMAL"], settings=quick, sources=[])
    assert "baked_from" not in back and not ts.bake.selected_to_active and top_tilt(ts) < 0.02


def hidden_targets():
    spare = bpy.data.objects["Crate_Opened"]
    home = bpy.data.collections["Opened"]
    refused(
        "hidden in the artist's scene (collection Opened)",
        "create_texture_set",
        name="Opened",
        resolution="512",
        objects=[{"name": "Crate_Opened"}],
    )
    assert (
        home.hide_viewport
        and home.hide_render
        and len(bpy.context.scene.open_painter.texture_sets) == 1
    )
    # A failure after the collection was shown hides it again.
    assign = sets.assign

    def broken(*args, **kwargs):
        raise RuntimeError("no")

    sets.assign = broken
    try:
        assert "error" in call(
            "create_texture_set",
            name="Opened",
            resolution="512",
            show=True,
            objects=[{"name": "Crate_Opened"}],
        )
    finally:
        sets.assign = assign
    assert (
        home.hide_viewport
        and home.hide_render
        and len(bpy.context.scene.open_painter.texture_sets) == 1
    )
    made = ok(
        "create_texture_set",
        name="Opened",
        resolution="512",
        show=True,
        objects=[{"name": "Crate_Opened"}],
    )
    assert made["shown"] == ["Opened"] and "Tell the artist" in made["shown_note"], made
    assert not home.hide_viewport and not home.hide_render
    assert np.allclose(spare.matrix_world.translation, PLACE), spare.matrix_world.translation
    assert abs(made["model_size_m"] - 1.0) < 1e-3, made
    assert "shown" not in ok("inspect_scene")["objects"][-1]


def raised(tag, scale):
    """Detail that stands above the game mesh, on a model whose objects carry a scale: the
    cage is a world length, and it goes as far out as the detail, up to the customary limit."""
    place = (4.0 + 3 * scale[0], 0.0, 0.6)
    block(f"{tag}_LOD0", collection(f"{tag}_LOD0", False), place=place, scale=scale)
    hidden = collection(f"{tag}_HighPoly", True)
    block(f"{tag}_High", hidden, relief=0.005, uv=False, place=place, scale=scale)
    block(f"{tag}_Tall", hidden, relief=0.03, uv=False, place=place, scale=scale)
    made = ok("create_texture_set", name=tag, resolution="512", objects=[{"name": f"{tag}_LOD0"}])
    assert abs(made["model_size_m"] - 1.0) < 1e-3, made
    ts = bpy.context.scene.open_painter.texture_sets[-1]
    quick = dict(device="CPU", samples=1)
    baked = ok(
        "bake_maps",
        maps=["NORMAL"],
        settings=quick,
        sources=[{"name": f"{tag}_High", "target": f"{tag}_LOD0"}],
    )
    found = baked["baked_from"]
    # Blender's own cage keeps its length across a face; one built as a mesh, for the uneven
    # scale, lies as low between its corners as at them.
    even = max(scale) == min(scale)
    outside = 0.005 * (LEAN if even else 3**0.5)
    # A tangent-space normal is written in the mesh's own axes: on the unevenly scaled block,
    # stretched to four times its height, the same slope leans far less there.
    lean = 0.05 if even else 0.004
    assert found["detail"]["outside_on"] == f"{tag}_LOD0", baked
    assert abs(found["detail"]["outside"] - outside) < 2e-6, baked
    assert (
        abs(found["cage"] - min(outside * 1.15 + 0.0005, 0.01)) < 2e-6 and "warning" not in found
    ), baked
    assert abs(slope(ts, 0.005, lean) - 1) < 0.1, (scale, slope(ts, 0.005, lean))
    # Taller than the customary cage: the answer says what is cut off and how to reach it.
    tall = ok(
        "bake_maps",
        maps=["NORMAL"],
        settings=quick,
        sources=[{"name": f"{tag}_Tall", "target": f"{tag}_LOD0"}],
    )
    found = tall["baked_from"]
    assert abs(found["detail"]["outside"] - 6 * outside) < 2e-5 and found["cage"] == 0.01, tall
    assert (
        "past the cage (0.010000)" in found["warning"] and "cage_extrusion" in found["warning"]
    ), tall
    # Rays that start inside the panel find nothing, and the padding smears its rim over it.
    assert abs(slope(ts, 0.03, lean) - 1) > 0.25, (scale, slope(ts, 0.03, lean))
    reached = ok(
        "bake_maps",
        maps=["NORMAL"],
        settings=dict(quick, cage_extrusion=0.06, ray_distance=0.07, separate_cage_distance=True),
    )
    assert reached["baked_from"]["cage"] == 0.06 and "warning" not in reached["baked_from"], reached
    assert abs(slope(ts, 0.03, lean) - 1) < 0.1, (scale, slope(ts, 0.03, lean))


def main():
    open_painter.register()
    low, high, lod = fixture()
    with tempfile.TemporaryDirectory() as folder:
        output_tools.ROOT = workshop.OUTPUT = Path(folder)
        bridge.connection = Line()
        bridge.session = sessions.Session(bpy.context, ())
        bridge.expires = bridge.ends = float("inf")
        bridge.session.grants = {"SET", "SCENE"}
        try:
            listing()
            print("GAME_STEP listing", flush=True)
            ok(
                "create_texture_set",
                name="Crate",
                resolution="512",
                objects=[{"name": "Crate_LOD0"}],
            )
            ts = bpy.context.scene.open_painter.texture_sets[0]
            pictures(lod)
            print("GAME_STEP pictures", flush=True)
            sources(ts, high)
            print("GAME_STEP sources", flush=True)
            hidden_targets()
            print("GAME_STEP hidden_targets", flush=True)
            # As modelled, scaled evenly (Blender's own cage, given the world length), and
            # scaled unevenly (a cage built in the world).
            for tag, scale in (
                ("Kit", (1, 1, 1)),
                ("Small", (0.25, 0.25, 0.25)),
                ("Uneven", (0.5, 0.25, 2)),
            ):
                raised(tag, scale)
                print(f"GAME_STEP raised {tag}", flush=True)
        finally:
            bridge.disconnect()
    print("MCP_GAME_ASSET_PASS", flush=True)


if __name__ == "__main__":
    faulthandler.dump_traceback_later(1200, exit=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
