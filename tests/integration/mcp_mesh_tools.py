"""The paired assistant's mesh tools, dispatched as the bridge does. No network.

Builds a two-part fixture, then tags, bakes, layers, paints, renders, exports and undoes
through the same entry point a relay request uses.
"""

import base64
import faulthandler
import sys
import tempfile
import traceback
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import open_painter
from open_painter.core import image_manager, layer_stack, texture_set_manager as sets
from open_painter.studio import bridge, output_tools, session as sessions, workshop


class Line:
    """Collects what the bridge would send to the companion."""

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
    request = {"id": f"{counter:032x}", "tool": tool, "args": args}
    result = bridge.dispatch(request)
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


def fixture():
    """A box and a separate plate in front of it, one mesh, one slot, one UV atlas."""
    scene = bpy.context.scene
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    vertices, faces, uvs = [], [], []
    for index, (center, half) in enumerate((((0, 0, 1), (1, 1, 1)), ((0, -1.2, 1), (0.5, 0.05, 0.4)))):
        start = len(vertices)
        vertices += [
            [c + h * s for c, h, s in zip(center, half, corner)]
            for corner in (
                (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
                (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1),
            )
        ]
        for side, face in enumerate(
            ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7), (3, 2, 1, 0))
        ):
            faces.append([start + v for v in face])
            x, y = (side % 4) * 0.25 + 0.01, index * 0.5 + (side // 4) * 0.25 + 0.01
            uvs += [(x, y), (x + 0.23, y), (x + 0.23, y + 0.23), (x, y + 0.23)]
    mesh = bpy.data.meshes.new("Crate")
    mesh.from_pydata(vertices, [], faces)
    layer = mesh.uv_layers.new(name="UVMap")
    layer.data.foreach_set("uv", np.asarray(uvs, np.float32).ravel())
    obj = bpy.data.objects.new("Crate", mesh)
    scene.collection.objects.link(obj)
    mesh.materials.append(bpy.data.materials.new("Artist material"))
    bpy.context.view_layer.objects.active = obj
    return obj


def channel(ts, name):
    from open_painter.evaluation.evaluator import LayerEvaluator

    LayerEvaluator(bpy.context.scene).evaluate_texture_set(ts.id, force=True)
    return image_manager.pixels(image_manager.output(ts, name).image)


def at(pixels, u, v):
    n = pixels.shape[0]
    return pixels[int(v * n), int(u * n), :3]


def permissions(obj):
    refused("connect again", "inspect_scene")
    refused("connect again", "edit_stack", summary="x", operations=[{"op": "remove", "layer": "a"}])
    assert call("connection_status")["allowed"] == []
    bridge.session.grants = {"SET"}
    refused("scene setup", "tag_parts", tags=[{"name": "a", "rules": [{"object": "*"}]}])
    refused("create_texture_set", "get_material")
    refused("unknown field", "inspect_scene", path="/etc/passwd")
    refused("unsupported", "execute_python", code="1")
    duplicate = {"id": "f" * 32, "tool": "connection_status", "args": {}}
    assert "error" not in bridge.dispatch(duplicate)
    assert "Duplicate" in bridge.dispatch(duplicate)["error"]
    bridge.session.grants = {"SET", "SCENE"}


def setup(obj):
    seen = ok("inspect_scene")
    assert seen["objects"][0]["name"] == "Crate" and seen["objects"][0]["slots"] == ["Artist material"]
    refused("no mesh named", "create_texture_set", name="X", objects=[{"name": "Nope"}])
    made = ok("create_texture_set", name="Crate", resolution="512", objects=[{"name": "Crate"}])
    assert made["texture_set"]["editing"], made
    ts = bpy.context.scene.open_painter.texture_sets[0]
    assert ts.assignments[0].original_material.name == "Artist material"
    parts = ok("list_parts")
    assert parts["total"] == 2 and parts["parts"][0][:3] == ["Crate", 0, 6], parts
    page = ok("list_parts", limit=1)
    assert page["next_offset"] == 1 and len(page["parts"]) == 1
    assert ok("list_parts", min_size=1.5)["total"] == 1
    refused("no faces match", "tag_parts", tags=[{"name": "none", "rules": [{"object": "*", "bounds_min": [50, 50, 50]}]}])
    refused("has parts 0 to 1", "tag_parts", tags=[{"name": "none", "rules": [{"object": "Crate", "parts": ["7"]}]}])
    tags = ok(
        "tag_parts",
        tags=[
            {"name": "body", "rules": [{"object": "Crate", "parts": ["0"]}]},
            {"name": "plate", "rules": [{"object": "*"}, {"object": "Crate", "parts": ["0"], "exclude": True}]},
            {"name": "top", "rules": [{"object": "Crate", "facing": [0, 0, 1], "angle": 20}]},
        ],
    )["tags"]
    assert [tags[k]["faces"] for k in ("body", "plate", "top")] == [6, 6, 2], tags
    return ts


def bake(ts):
    result = ok(
        "bake_maps",
        maps=["AO", "CURVATURE", "POSITION", "WORLD_NORMAL"],
        settings={"samples": 4, "device": "CPU"},
    )
    maps = result["texture_set"]["baked_maps"]   # curvature bakes at several radii
    assert {"AO", "CURVATURE", "CURVATURE_WIDE", "POSITION", "WORLD_NORMAL"} <= set(maps), result
    assert "NORMAL" not in maps and set(maps.values()) == {512}, maps
    assert len([m for m in bridge.connection.sent if "progress" in m]) >= 4
    refused("no editable field", "bake_maps", maps=["AO"], settings={"high_objects": []})


def stack(ts):
    for topic in open_painter.studio.contract.TOPICS:
        assert ok("describe_fields", topic=topic), topic
    assert ok("describe_fields", topic="text")["fonts"]
    tag = {"source": "MESH", "mesh": {"kind": "ATTRIBUTE"}}
    result = ok(
        "edit_stack",
        summary="Body and plate",
        operations=[
            {"op": "add_layer", "id": "new:body", "name": "Body", "kind": "FOLDER"},
            {"op": "add_layer", "id": "new:paint", "name": "Paint", "parent": "new:body",
             "channels": {"BASE_COLOR": "#c81e1e", "ROUGHNESS": 0.4, "METALLIC": 0}},
            {"op": "add_layer", "id": "new:wear", "name": "Wear", "parent": "new:body",
             "channels": {"BASE_COLOR": {"color": "#9a9a9a"}, "METALLIC": 1}},
            {"op": "add_mask", "id": "new:wear_mask", "layer": "new:wear", "values": {"source": "GENERATOR", "generator": "EDGE_WEAR"}},
            {"op": "add_mask", "id": "new:body_mask", "layer": "new:body",
             "values": {"source": "MESH", "mesh": {"kind": "ATTRIBUTE", "attribute": "op_tag_body"}}},
            {"op": "add_layer", "id": "new:plate", "name": "Plate", "channels": {"BASE_COLOR": "#1e3cc8", "ROUGHNESS": 0.2}},
            {"op": "add_mask", "id": "new:plate_mask", "layer": "new:plate",
             "values": {**tag, "mesh": {"kind": "ATTRIBUTE", "attribute": "op_tag_plate"}}},
            {"op": "add_effect", "id": "new:blur", "layer": "new:paint", "channel": "BASE_COLOR", "kind": "LEVELS", "values": {"gamma": 1.0}},
            {"op": "set_surface", "values": {"height_distance": 0.02}},
        ],
    )
    assert len(ts.layers) == 4 and len(result["new"]) == 8, result
    assert [layer.name for layer in ts.layers] == ["Body", "Paint", "Wear", "Plate"]
    paint = next(layer for layer in ts.layers if layer.name == "Paint")
    assert {c.channel for c in paint.channels if c.enabled} == {"BASE_COLOR", "ROUGHNESS", "METALLIC"}
    color = channel(ts, "BASE_COLOR")
    body, plate = at(color, 0.125, 0.125), at(color, 0.125, 0.625)
    assert body[0] > 0.4 > body[2] and plate[2] > 0.4 > plate[0], (body, plate)
    # One bad operation, and nothing of the batch lands.
    before = len(ts.layers)
    for text, operation in (
        ("no editable field", {"op": "set", "layer": "new:paint", "values": {"stroke_key": "x"}}),
        ("must be from", {"op": "set", "layer": "new:paint", "values": {"opacity": 7}}),
        ("choose one of", {"op": "set", "layer": "new:paint", "values": {"blend_mode": "GLOW"}}),
        ("no layer", {"op": "set", "layer": "Ghost", "values": {"opacity": 1}}),
        ("no installed font", {"op": "add_mask", "id": "new:t", "layer": "new:paint", "values": {"source": "TEXT", "text": {"font": "/etc/passwd"}}}),
        ("tag_parts", {"op": "add_mask", "id": "new:t", "layer": "new:paint", "values": {**tag, "mesh": {"kind": "ATTRIBUTE", "attribute": "op_tag_none"}}}),
        ("already used", {"op": "add_layer", "id": "new:paint", "name": "Again"}),
        ("into or beside itself", {"op": "move", "layer": "new:body", "parent": "new:body"}),
    ):
        refused(text, "edit_stack", summary="x", operations=[{"op": "add_layer", "id": "new:ok", "name": "Fine"}, operation])
        assert len(ts.layers) == before and "new:ok" not in bridge.session.aliases, operation
    refused("bake missing maps", "edit_stack", summary="x", operations=[
        {"op": "add_mask", "id": "new:thick", "layer": "new:paint", "values": {"source": "BAKED", "map_type": "THICKNESS"}}])
    ok("edit_stack", summary="Arrange", operations=[
        {"op": "duplicate", "layer": "new:body", "id": "new:copy", "name": "Body copy"},
        {"op": "move", "layer": "new:copy", "below": "new:body"},
        {"op": "set", "layer": "new:copy", "values": {"visible": False}},
        {"op": "set", "layer": "new:wear", "mask": "new:wear_mask", "values": {"amount": 0.6}},
        {"op": "remove", "layer": "new:paint", "channel": "BASE_COLOR", "effect": "new:blur"},
    ])
    assert [layer.name for layer in ts.layers][:4] == ["Body copy", "Paint", "Wear", "Body"]
    assert len({layer.id for layer in ts.layers}) == len(ts.layers) == 7
    detail = ok("get_material", layer="new:wear")["layer"]
    assert abs(detail["masks"][0]["values"]["amount"] - 0.6) < 1e-4, detail
    assert len(ok("get_material")["layers"]) == 7
    assert ok("undo_change")["layers"] == 4 and ok("get_material", layer="new:paint")


def evaluators(ts):
    """The side-by-side CPU evaluation gives the same pixels as one channel after another."""
    from open_painter.evaluation.evaluator import LayerEvaluator

    assert ok("configure_texture_set", evaluation="CPU")["texture_set"]["evaluation"] == "CPU"
    names = ("BASE_COLOR", "ROUGHNESS", "METALLIC", "HEIGHT", "NORMAL")

    def pixels():
        return {name: np.array(image_manager.pixels(image_manager.output(ts, name).image)) for name in names}

    def spoil():
        for name in names:
            image_manager.output(ts, name).dirty = True

    spoil()
    LayerEvaluator(bpy.context.scene).evaluate_texture_set(ts.id)
    alone = pixels()
    spoil()
    ok("render_view", map="BASE_COLOR", width=128)
    together = pixels()
    for name in names:
        assert np.array_equal(alone[name], together[name]), name
    assert np.ptp(alone["BASE_COLOR"][..., 0]) > 0.5
    assert ok("configure_texture_set", evaluation="LIVE")["texture_set"]["evaluation"] == "LIVE"


def decal(ts):
    ok("edit_stack", summary="Sign", operations=[
        {"op": "add_decal", "id": "new:sign", "name": "Sign", "pixels": 512, "roughness": 0.9,
         "frame": {"origin": [0, -1.25, 1], "axis_u": [1, 0, 0], "axis_v": [0, 0, 1], "extent": [0.8, 0.4]},
         "art": [{"rect": [0, 0, 1, 1], "color": "#ffffff"}, {"text": "07", "at": [0.5, 0.25], "size": 0.5, "color": "#000000"}]}])
    front = channel(ts, "BASE_COLOR")[int(0.51 * 512) : int(0.74 * 512), int(0.01 * 512) : int(0.24 * 512), :3]
    assert front.min() < 0.05 and front.max() > 0.95 and 0.3 < (front.min(axis=2) > 0.9).mean() < 0.95
    ok("edit_stack", summary="Glass and screen", operations=[
        {"op": "add_layer", "id": "new:clear", "name": "Clear", "channels": {"OPACITY": 0.3}},
        {"op": "add_decal", "id": "new:screen", "name": "Screen", "pixels": 64, "opacity": 1, "glow": 0.5,
         "frame": {"origin": [0, -1.25, 1], "axis_u": [1, 0, 0], "axis_v": [0, 0, 1], "extent": [0.4, 0.2]},
         "art": [{"rect": [0, 0, 1, 1], "color": "#00ff00"}]}])
    middle, corner = (0.01 + 0.115, 0.5 + 0.01 + 0.115), (0.02, 0.52)
    assert at(channel(ts, "OPACITY"), *middle)[0] > 0.95 and abs(at(channel(ts, "OPACITY"), *corner)[0] - 0.3) < 0.02
    glow = at(channel(ts, "EMISSION"), *middle)
    assert abs(glow[1] - 0.5) < 0.03 and glow[0] < 0.02 and at(channel(ts, "EMISSION"), *corner).max() < 0.02, glow
    ok("undo_change")
    # Artwork without a size matches the texels under it in a 4096 set: bilinear filtering then
    # keeps clean edges. A part with denser UVs than the rest gets denser artwork.
    from open_painter.studio.stack_tools import fitting

    obj = ts.assignments[0].object
    uv = obj.data.uv_layers.active.data
    axes = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)
    front = next(p for p in obj.data.polygons if (obj.matrix_world.to_3x3() @ p.normal).normalized().y < -0.99
                 and abs((obj.matrix_world @ p.center).y + 1.25) < 0.01)
    ring = [uv[i].uv.copy() for i in front.loop_indices]
    area = front.area * abs(obj.matrix_world.determinant()) ** (2 / 3)
    covered = abs(sum(a.x * b.y - a.y * b.x for a, b in zip(ring, ring[1:] + ring[:1]))) / 2
    expected = 1.25 * 4096 * 0.4 * (covered / area) ** 0.5
    found = fitting(ts, [0, -1.25, 1], axes, [0.4, 0.2], 0.04)
    assert abs(found - min(2048, expected)) < 2, (found, expected)
    middle_uv = sum(ring, ring[0] * 0) / len(ring)
    for index, point in zip(front.loop_indices, ring):
        uv[index].uv = middle_uv + (point - middle_uv) / 2
    obj.data.update()
    assert abs(fitting(ts, [0, -1.25, 1], axes, [0.4, 0.2], 0.04) - min(2048, expected) / 2) < 2
    for index, point in zip(front.loop_indices, ring):
        uv[index].uv = point
    obj.data.update()
    ok("edit_stack", summary="Fitted", operations=[
        {"op": "add_decal", "id": "new:fitted", "name": "Fitted",
         "frame": {"origin": [0, -1.25, 1], "axis_u": [1, 0, 0], "axis_v": [0, 0, 1], "extent": [0.4, 0.2]},
         "art": [{"rect": [0, 0, 1, 1], "color": "#00ff00"}]}])
    assert at(channel(ts, "BASE_COLOR"), *middle)[1] > 0.95
    ok("undo_change")
    back = at(channel(ts, "BASE_COLOR"), 0.625, 0.625)   # the plate's far side: the decal faces away from it
    assert back[2] > 0.4 > back[0], back


def paint(ts):
    refused("away from the surface", "paint_strokes", id="new:far", strokes=[{"points": [[9, 9, 9]], "radius": 0.1}])
    stray = [{"points": [[9, 9, 9]], "radius": 0.1}] * 10
    refused("strokes[7]", "paint_strokes", id="new:far", strokes=stray)
    refused("and 2 more", "paint_strokes", id="new:far", strokes=stray)
    done = ok("paint_strokes", id="new:mark", name="Mark", strokes=[
        {"points": [[-0.8, -1, 1.8], [0.8, -1, 1.8]], "radius": 0.12, "color": "#00ff00", "roughness": 0.1}])
    assert done["samples"] > 10, done
    color = channel(ts, "BASE_COLOR")
    assert at(color, 0.125, 0.01 + 0.23 * 0.9)[1] > 0.8, at(color, 0.125, 0.217)
    ok("paint_strokes", id="new:scrape", mask_layer="new:wear", strokes=[
        {"points": [[0, -1, 0.1], [0, -1, 0.3]], "radius": 0.08}])
    wear = next(layer for layer in ts.layers if layer.name == "Wear")
    assert wear.masks[-1].source == "STROKES"
    count = len(bpy.context.scene.open_painter.strokes)
    ok("undo_change")
    assert len(bpy.context.scene.open_painter.strokes) == count - 1 and len(wear.masks) == 1


def respect(ts):
    """The artist's own painting and locks survive whatever is asked."""
    layer = layer_stack.add(ts, "PAINT", "Artist paint")
    identifier = layer.id
    refused("artist painted or locked", "edit_stack", summary="x", operations=[{"op": "remove", "layer": "Artist paint"}])
    refused("artist painted or locked", "edit_stack", summary="x", operations=[{"op": "set", "layer": identifier, "values": {"opacity": 0.1}}])
    assert any(item.id == identifier for item in ts.layers)
    refused("changed since", "undo_change")


def library(ts):
    found = ok("search_library", query="rust")["assets"]
    assert found and ok("search_library", asset_id=found[0]["id"])["id"] == found[0]["id"]
    count = len(ts.layers)
    ok("author_material", summary="Smart material", commands=[
        {"op": "insert_asset", "id": "new:dust", "asset_id": "effect:" + next(
            a["id"][7:] for a in ok("search_library", query="dust", limit=80)["assets"] if a["id"].startswith("effect:"))}])
    assert len(ts.layers) > count
    ok("edit_stack", summary="Tune", operations=[{"op": "set", "layer": "new:dust", "values": {"opacity": 0.5}}])
    refused("use one of", "author_material", summary="x", commands=[{"op": "assign_texture", "layer_id": "a", "image_id": "b"}])
    count = len(ts.layers)
    aged = ok("age_material", settings={"age_years": 12, "material": "CARBON_STEEL"})
    assert aged["condition"] and len(ts.layers) > count, aged
    refused("no editable field", "age_material", settings={"state_data": "{}"})
    refused("choose one of", "age_material", settings={"age_years": 80, "events": [{"year": 3, "kind": "EXPLODE"}]})
    assert ts.aging.age_years == 12 and not len(ts.aging.events)   # a refused request changes no setting
    ok("age_material", settings={"use_history": True, "periods": [{"years": 5, "environment": "COASTAL"}, {"years": 7}]})
    history = ok("aging_timeline", years=[0, 5, 12])
    assert history["samples"][0]["directed"]["dust"] == 0
    refused("current age", "aging_timeline", years=[14])
    ok("edit_stack", summary="Make extra dust follow the simulation", operations=[
        {"op":"add_layer","id":"new:accum","name":"Extra dust","channels":{"ROUGHNESS":.86}},
        {"op":"add_mask","layer":"new:accum","id":"new:signal",
         "values":{"source":"GENERATOR","generator":"AGE","age_signal":"dust"}}])
    from open_painter.evaluation.mask_eval import evaluate_masks
    def dust():
        layer = next(item for item in ts.layers if item.name=="Extra dust")
        return float(evaluate_masks(ts, layer, 128, 0, 128, {}, {}).mean())
    amount = history["samples"][-1]["directed"]["dust"]
    assert abs(dust() - amount) < 1e-6 and amount > 0, (dust(),amount)
    ok("age_material", settings={"age_years":0, "use_history":False, "periods":[]})
    assert dust() == 0
    ok("undo_change")
    assert ts.aging.age_years == 12 and ts.aging.use_history and len(ts.aging.periods)==2
    assert abs(dust()-amount) < 1e-6
    ok("undo_change")
    ok("age_material", action="REMOVE")
    assert len(ts.layers) == count and not ts.aging.folder_id
    ok("undo_change")
    assert ts.aging.folder_id == aged["folder"] and len(ts.layers) > count
    ok("age_material", action="REMOVE")
    assert len(ts.layers) == count
    ok("run_action", action="bake_doctor", values={"action": "CHECK"})
    refused("choose one of", "run_action", action="director_run")


def output(ts):
    flat = ok("render_view", map="BASE_COLOR", width=128)
    assert "image" not in flat and flat["note"] and flat["statistics"]["maximum"][1] > 0.5, flat
    baked = ok("render_view", baked="POSITION", width=128)["statistics"]
    assert baked["minimum"][2] < 0.2 and baked["maximum"][2] > 0.8, baked
    covered = ok("render_view", mask_layer="new:plate", width=128)["statistics"]
    assert covered["minimum"][0] == 0 and covered["maximum"][0] == 1 and 0.05 < covered["mean"][0] < 0.6, covered
    refused("requires a baked", "render_view", baked="THICKNESS")
    refused("one of map, baked", "render_view", baked="AO", map="ROUGHNESS")
    bridge.session.grants.add("VIEWS")
    scenes, objects = len(bpy.data.scenes), len(bpy.data.objects)
    picture = ok("render_view", engine="CYCLES", samples=4, width=256, height=192, view="FRONT_RIGHT")
    data = base64.b64decode(picture["image"]["data"])
    assert data[:3] == b"\xff\xd8\xff" and picture["size"] == [256, 192]
    assert (len(bpy.data.scenes), len(bpy.data.objects)) == (scenes, objects)
    refused("no object named", "render_view", hide=["Ghost"])
    result = ok("export_textures", preset="UNREAL", resolution="1024", settings={"bit_depth": "16"})
    folder = output_tools.ROOT / result["directory"].removeprefix("~/OpenPainter/")
    assert len(result["files"]) >= 3 and all((folder / name).is_file() for name in result["files"]), result
    assert any(name.endswith(".openpaintmaterial") for name in result["files"])
    assert ts.resolution == "512" and ts.export.preset != "UNREAL"
    # The fixture is baked at its working size, which is too coarse for this export.
    assert "smaller than this 1024 px export" in result["note"], result
    assert str(Path.home()) not in str(result)
    # A scene field cannot travel in a portable material. The finished maps are kept all the same.
    ok("edit_stack", summary="Height band", operations=[
        {"op": "add_layer", "id": "new:band", "name": "Band", "channels": {"ROUGHNESS": 0.2}},
        {"op": "add_mask", "id": "new:band_mask", "layer": "new:band",
         "values": {"source": "SCENE", "influence": {"kind": "WORLD_HEIGHT", "bounds": [0, 1]}}}])
    result = ok("export_textures")
    folder = output_tools.ROOT / result["directory"].removeprefix("~/OpenPainter/")
    assert "was not saved" in result["note"] and "smaller than" not in result["note"], result
    assert len(result["files"]) == 8 and {path.name for path in folder.iterdir()} == set(result["files"])
    ok("undo_change")


def main():
    open_painter.register()
    obj = fixture()
    with tempfile.TemporaryDirectory() as folder:
        output_tools.ROOT = workshop.OUTPUT = Path(folder)
        bridge.connection = Line()
        bridge.session = sessions.Session(bpy.context, ())
        bridge.expires = bridge.ends = float("inf")
        try:
            permissions(obj)
            ts = setup(obj)
            for step in (bake, stack, evaluators, decal, paint, library, output, respect):
                step(ts)
                print("MCP_STEP", step.__name__, flush=True)
            other = sets.create(bpy.context.scene, "Artist set", 512)
            refused("this session may edit its own", "configure_texture_set", texture_set=other.id)
        finally:
            bridge.disconnect()
    print("MCP_MESH_TOOLS_PASS", flush=True)


if __name__ == "__main__":
    # A blocked render would otherwise only show as a timeout, without saying where.
    faulthandler.dump_traceback_later(240, exit=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
