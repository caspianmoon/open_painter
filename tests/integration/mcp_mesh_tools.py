"""The paired assistant's mesh tools, dispatched as the bridge does. No network.

Builds a two-part fixture, then tags, bakes, layers, paints, renders, exports and undoes
through the same entry point a relay request uses.
"""

import base64
import faulthandler
import json
import sys
import tempfile
import traceback
from pathlib import Path

import bmesh
import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import open_painter
from open_painter.core import image_manager, layer_stack, texture_set_manager as sets
from open_painter.studio import artwork, bridge, output_tools, session as sessions, workshop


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
    # A refusal names the tick box as the Assistant tab shows it.
    refused("start a new session", "inspect_scene")
    refused("tick Edit", "edit_stack", summary="x", operations=[{"op": "remove", "layer": "a"}])
    assert call("connection_status")["allowed"] == []
    bridge.session.grants = {"SET"}
    refused("tick Set up this scene", "tag_parts", tags=[{"name": "a", "rules": [{"object": "*"}]}])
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
    # The curvature maps' edge is as wide as the model calls for, and the answer says how wide.
    from open_painter.studio import scene_tools

    factory = ts.bake.bl_rna.properties["mean_curvature_distance"].default
    assert abs(result["edge_width"] - factory / scene_tools.fit(ts)) < 1e-6, result
    assert "fitted" not in result, "create_texture_set had fitted the reaches already"
    # A set made in Blender keeps its factory reaches until an assistant bakes it: they are
    # fitted then, except the one the assistant names.
    ts.bake.mean_curvature_distance = factory
    ts.bake.ray_distance = ts.bake.bl_rna.properties["ray_distance"].default
    again = ok("bake_maps", maps=["CURVATURE"], settings={"samples": 4, "device": "CPU", "ray_distance": 0.1})
    assert set(again["fitted"]) == {"mean_curvature_distance"} and "follow this model" in again["note"], again
    assert abs(again["edge_width"] - result["edge_width"]) < 1e-6 and abs(ts.bake.ray_distance - 0.1) < 1e-6
    chosen = ok("bake_maps", maps=["AO", "CURVATURE", "POSITION", "WORLD_NORMAL"],
                settings={"samples": 4, "device": "CPU", "mean_curvature_distance": 0.02})
    assert chosen["edge_width"] == 0.02 and "fitted" not in chosen, chosen
    # A length the session set stays as set in its later bakes, though it is the factory value.
    assert abs(ts.bake.ray_distance - 0.1) < 1e-6, ts.bake.ray_distance
    ts.bake.mean_curvature_distance = result["edge_width"]
    ok("bake_maps", maps=["AO", "CURVATURE", "POSITION", "WORLD_NORMAL"], settings={"samples": 4, "device": "CPU"})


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
    # A step taken back, or a layer removed, frees its ids: the corrected step keeps them.
    note = {"op": "add_layer", "id": "new:note", "name": "Note", "channels": {"ROUGHNESS": 0.3}}
    spot = {"op": "add_mask", "id": "new:spot", "layer": "new:note", "values": {"source": "FILL"}}
    ok("edit_stack", summary="Note", operations=[note, spot])
    first = bridge.session.aliases["new:note"]
    refused("already used", "edit_stack", summary="x", operations=[note])
    refused("already used", "edit_stack", summary="x", operations=[dict(spot, layer="new:paint")])
    refused("already used", "author_material", summary="x", commands=[
        {"op": "add_layer", "id": "new:note", "name": "Note", "kind": "FILL"}])
    ok("undo_change")
    ok("edit_stack", summary="Note again", operations=[note, spot])
    assert bridge.session.aliases["new:note"] != first and len(ts.layers) == 5
    refused("already used", "edit_stack", summary="x", operations=[note])
    ok("edit_stack", summary="Another note", operations=[{"op": "remove", "layer": "new:note"}, note])
    assert [layer.name for layer in ts.layers].count("Note") == 1
    ok("edit_stack", summary="No note", operations=[{"op": "remove", "layer": "new:note"}])
    ok("author_material", summary="Note", commands=[
        {"op": "add_layer", "id": "new:note", "name": "Note", "kind": "FILL"}])
    for _ in range(4):
        ok("undo_change")
    assert [layer.name for layer in ts.layers] == ["Body", "Paint", "Wear", "Plate"]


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

    # A picture of the model pads these maps into the gaps between UV islands, as the live
    # engine and the exporter do, and puts every texel back: the stored maps are the exporter's
    # source, and an export with padding off must not carry a picture's padding.
    from open_painter.evaluation.uv_gutters import padded

    during, render = {}, output_tools.Stage.render

    def watched(stage, path):
        during.update(pixels())
        return render(stage, path)

    output_tools.Stage.render = watched
    try:
        ok("render_view", engine="CYCLES", samples=1, width=128, height=128)
    finally:
        output_tools.Stage.render = render
    after = pixels()
    for name in names:
        assert np.array_equal(alone[name], after[name]), name
    assert np.array_equal(during["BASE_COLOR"], padded(ts, alone["BASE_COLOR"]))
    assert not np.array_equal(during["BASE_COLOR"], alone["BASE_COLOR"]), "nothing was padded"

    # The live stack is never built at the size it is leaving: for a deep one that is gigabytes.
    from open_painter.evaluation import shader_preview

    built, tick = [], shader_preview.tick

    def counted(scene, live, *args, **settings):
        built.append(live.resolution)
        return tick(scene, live, *args, **settings)

    size, ts.resolution = ts.resolution, "1024"
    shader_preview.tick = counted
    try:
        state = ok("configure_texture_set", evaluation="LIVE", resolution=size)["texture_set"]
        ok("configure_texture_set", evaluation="CPU", resolution="1024")
        ok("configure_texture_set", evaluation="LIVE", resolution=size)
    finally:
        shader_preview.tick = tick
    assert state["evaluation"] == "LIVE" and built and set(built) == {size}, built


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
    # Artwork without a size has three pixels to each texel under it: bilinear filtering then keeps
    # clean edges. A part with denser UVs than the rest gets denser artwork.
    fitting = artwork.fitting
    from open_painter.studio.stack_tools import density

    obj = ts.assignments[0].object
    uv = obj.data.uv_layers.active.data
    axes = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)
    front = next(p for p in obj.data.polygons if (obj.matrix_world.to_3x3() @ p.normal).normalized().y < -0.99
                 and abs((obj.matrix_world @ p.center).y + 1.25) < 0.01)
    ring = [uv[i].uv.copy() for i in front.loop_indices]
    area = front.area * abs(obj.matrix_world.determinant()) ** (2 / 3)
    covered = abs(sum(a.x * b.y - a.y * b.x for a, b in zip(ring, ring[1:] + ring[:1]))) / 2
    expected = 3 * 2048 * 0.4 * (covered / area) ** 0.5
    found, soft = fitting([0.4, 0.2], density(ts, [0, -1.25, 1], axes, [0.4, 0.2], 0.04), 2048)
    assert abs(found - expected) < 2 and expected < 2048 and soft, (found, expected)
    assert fitting([0.4, 0.2], 0, 1024) == (384, True)            # no mesh to measure
    assert fitting([4, 2], covered / area, 8192) == (2048, False)  # too large for three to a texel
    middle_uv = sum(ring, ring[0] * 0) / len(ring)
    for index, point in zip(front.loop_indices, ring):
        uv[index].uv = middle_uv + (point - middle_uv) / 2
    obj.data.update()
    halved, _ = fitting([0.4, 0.2], density(ts, [0, -1.25, 1], axes, [0.4, 0.2], 0.04), 2048)
    assert abs(halved - expected / 2) < 2, (halved, expected)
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
    # Lettering too small for the texels under it does not read on the model, and a picture from
    # a distance does not show that. The answer says so, with the resolution that would do.
    side = int(ts.resolution)
    texels = side * (covered / area) ** 0.5               # of this set, per metre of the plate

    def lettered(name, size, extent=(0.8, 0.4)):
        result = ok("edit_stack", summary=name, operations=[
            {"op": "add_decal", "id": f"new:lettering_{name.lower()}", "name": name,
             "frame": {"origin": [0, -1.25, 1], "axis_u": [1, 0, 0], "axis_v": [0, 0, 1], "extent": list(extent)},
             "art": [{"rect": [0, 0, 1, 1], "color": "#ffffff"},
                     {"text": "LOT 7", "at": [0.5, 0.5], "size": 0.4, "color": "#000000"},
                     {"text": "KEEP DRY", "at": [0.5, 0.15], "size": size, "color": "#000000"}]}])
        ok("undo_change")
        return result.get("notes")

    assert 0.2 * 0.4 * texels > 8.5, texels
    assert lettered("Clear", 0.2) is None
    tall = 0.1 * 0.4 * texels
    assert 4.5 < tall < 5.5 and tall * 2 >= 8, tall
    assert lettered("Small", 0.1) == [
        f"Small: its smallest lettering is 5 texels tall at {side} px, and a capital needs about 8 "
        f"to read. Make it larger, or raise the set's resolution: it reads at {side * 2}."]
    assert 0.005 * 0.4 * texels * 8192 / side < 8
    assert lettered("Tiny", 0.005) == [
        f"Tiny: its smallest lettering is less than one texel tall at {side} px, and a capital needs "
        "about 8 to read. Make it larger: no resolution of the set would let it read."]
    # The lettering's height on the model decides, not its share of the artwork.
    assert 0.1 * 0.7 * texels > 8.5
    assert lettered("Taller", 0.1, (0.8, 0.7)) is None


def redrawn(ts):
    """A decal is drawn for the texels under it, and again when the set's resolution changes."""
    from open_painter.export import exporter

    frame = {"origin": [0, -1.25, 1], "axis_u": [1, 0, 0], "axis_v": [0, 0, 1], "extent": [0.9, 0.6]}
    art = [{"rect": [0, 0, 1, 1], "color": "#ffffff"},
           {"text": "LOT 7", "at": [0.5, 0.45], "size": 0.35, "color": "#000000"},
           {"text": "KEEP DRY", "at": [0.5, 0.12], "size": 0.18, "color": "#000000"}]

    def picture(name, key="BASE_COLOR"):
        layer = next(layer for layer in ts.layers if layer.name == name)
        return next(prop.image for prop in layer.channels if prop.channel == key)

    def lettering():
        """The plate's lettering in the base color, as squares of 80 texels at 512."""
        scale = int(ts.resolution) // 512
        return channel(ts, "BASE_COLOR")[280 * scale : 360 * scale, 24 * scale : 104 * scale, 0]

    def error():
        """How far the texels are from the area they stand for, seen at twice the size."""
        now = lettering()
        ok("configure_texture_set", resolution="1024")
        close = lettering().reshape(80, 2, 80, 2).mean(axis=(1, 3))
        ok("configure_texture_set", resolution="512")
        assert close.min() < 0.05 and close.max() > 0.95
        return float(((now - close) ** 2).mean() ** 0.5)

    ok("edit_stack", summary="Drawn too large", operations=[
        {"op": "add_decal", "id": "new:large", "name": "Large", "pixels": 1600, "frame": frame, "art": art}])
    skipping = error()
    assert tuple(picture("Large").size) == (1600, 1067), "a size the assistant names is kept"
    ok("undo_change")
    ok("edit_stack", summary="Label", operations=[
        {"op": "add_decal", "id": "new:label", "name": "Label", "roughness": 0.3, "frame": frame, "art": art}])
    label, rough = picture("Label"), picture("Label", "ROUGHNESS")
    size, first = tuple(label.size), image_manager.pixels(label)
    assert 32 < size[0] < 512 and size == tuple(rough.size), size
    fitted = error()
    print(f"LETTERING error {fitted:.4f}, drawn for 4096 {skipping:.4f}", flush=True)
    assert fitted < 0.6 * skipping, (fitted, skipping)
    # ``error`` went to 1024 and back: the same picture as before, drawn anew.
    assert tuple(label.size) == size and np.array_equal(image_manager.pixels(label), first)
    ok("configure_texture_set", resolution="1024")
    for image in (label, rough):
        assert abs(image.size[0] - 2 * size[0]) <= 1, (tuple(image.size), size)
    assert abs(image_manager.pixels(rough)[..., :3] - 0.3).max() < 1e-6
    # An undo takes the note on a picture back and leaves its pixels, so the note may be wrong.
    note = json.loads(label[artwork.KEY])
    label[artwork.KEY] = json.dumps(dict(note, soft=not note["soft"]))
    ok("configure_texture_set", resolution="512")
    assert tuple(label.size) == size and np.array_equal(image_manager.pixels(label), first)
    ok("configure_texture_set", resolution="1024")
    # The artist's own marks on a picture outweigh its sharpness.
    marked = image_manager.pixels(label)
    marked[:40, :40] = (1, 0, 0, 1)
    label.pixels.foreach_set(marked.ravel())
    label.update()
    ok("configure_texture_set", resolution="512")
    assert tuple(rough.size) == size and abs(label.size[0] - 2 * size[0]) <= 1
    assert np.array_equal(image_manager.pixels(label), marked)
    # And nothing an assistant does takes away a picture they painted on.
    refused("painted or locked", "undo_change")
    refused("painted or locked", "edit_stack", summary="x", operations=[{"op": "remove", "layer": "new:label"}])
    layer_stack.remove(ts, next(i for i, layer in enumerate(ts.layers) if layer.name == "Label"))
    # An export that is larger than the working size gets pictures of its own size.
    ok("edit_stack", summary="Label", operations=[
        {"op": "add_decal", "id": "new:label", "name": "Label", "frame": frame, "art": art}])
    label, seen, export = picture("Label"), [], exporter.export

    def spy(*args, **options):
        seen.append(label.size[0])
        return export(*args, **options)

    exporter.export = spy
    try:
        ok("export_textures", preset="UNREAL", resolution="1024")
    finally:
        exporter.export = export
    assert len(seen) == 1 and abs(seen[0] - 2 * size[0]) <= 1 and tuple(label.size) == size, (seen, size)
    ok("undo_change")


def shared(identifier):
    """A picture that two sets show follows the larger one."""
    project = bpy.context.scene.open_painter

    def found(key):
        return next(ts for ts in project.texture_sets if ts.id == key)

    ok("edit_stack", summary="Label", operations=[
        {"op": "add_decal", "id": "new:tag", "name": "Tag", "art": [{"text": "7", "size": 0.8}],
         "frame": {"origin": [0, -1.25, 1], "axis_u": [1, 0, 0], "axis_v": [0, 0, 1], "extent": [0.6, 0.6]}}])
    index = next(i for i, ts in enumerate(project.texture_sets) if ts.id == identifier)
    copy = sets.duplicate(bpy.context.scene, index).id
    ts = found(identifier)
    layer = next(layer for layer in ts.layers if layer.name == "Tag")
    image = next(prop.image for prop in layer.channels if prop.channel == "BASE_COLOR")
    side, small = image.size[0], ts.resolution
    large = str(int(small) * 2)
    found(copy).resolution = large
    assert abs(image.size[0] - 2 * side) <= 1, (tuple(image.size), side)
    ts.resolution = large
    ts.resolution = small
    assert abs(image.size[0] - 2 * side) <= 1, "the copy still shows it at the larger size"
    found(copy).resolution = small
    assert image.size[0] == side
    ok("undo_change")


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
    scrape = [{"points": [[0, -1, 0.1], [0, -1, 0.3]], "radius": 0.08}]
    refused("With mask_layer, id names the painted mask", "paint_strokes", id="new:wear", mask_layer="new:wear", strokes=scrape)
    ok("paint_strokes", id="new:scrape", mask_layer="new:wear", strokes=scrape)
    wear = next(layer for layer in ts.layers if layer.name == "Wear")
    assert wear.masks[-1].source == "STROKES"
    count = len(bpy.context.scene.open_painter.strokes)
    ok("undo_change")
    assert len(bpy.context.scene.open_painter.strokes) == count - 1 and len(wear.masks) == 1
    # The answer says which tagged part the strokes landed on, and warns when their layer is
    # limited to another one: a point behind the plate lands on the box or on the plate's back.
    assert "note" not in done and done["landed_on"] == {"body": 1.0}, done
    ok("edit_stack", summary="Plate wear", operations=[
        {"op": "add_layer", "id": "new:plate_group", "name": "Plate group", "kind": "FOLDER"},
        {"op": "add_mask", "id": "new:plate_only", "layer": "new:plate_group",
         "values": {"source": "MESH", "mesh": {"kind": "ATTRIBUTE", "attribute": "op_tag_plate"}}},
        {"op": "add_layer", "id": "new:plate_wear", "name": "Plate wear", "parent": "new:plate_group", "channels": {"ROUGHNESS": 0.9}}])
    hit = ok("paint_strokes", id="new:plate_hand", mask_layer="new:plate_wear", strokes=[
        {"points": [[-0.4, -1.26, 1], [0.4, -1.26, 1]], "radius": 0.05}])
    assert hit["landed_on"] == {"plate": 1.0} and "note" not in hit, hit
    ok("undo_change")
    missed = ok("paint_strokes", id="new:plate_hand", mask_layer="new:plate_wear", strokes=[
        {"points": [[-0.4, -1.05, 1], [0.4, -1.05, 1]], "radius": 0.05}])
    assert missed["landed_on"] == {"body": 1.0}, missed
    assert "Only 0% of these strokes" in missed["note"] and "limit it to plate" in missed["note"], missed
    ok("undo_change")
    ok("undo_change")


def returning(ts):
    """A later session may change what an earlier one painted, until the artist changes it."""
    strokes = [{"points": [[-0.8, -1, 0.5], [0.8, -1, 0.5]], "radius": 0.1, "color": "#00ff00"}]
    ok("edit_stack", summary="Rim", operations=[
        {"op": "add_layer", "id": "new:rim", "name": "Rim", "channels": {"ROUGHNESS": 0.9}}])
    ok("paint_strokes", id="new:rim_hand", mask_layer="new:rim", strokes=strokes)
    ok("paint_strokes", id="new:dabs", name="Dabs", strokes=strokes)
    first, marks = bridge.session, bpy.context.scene.open_painter.strokes
    rim, dabs = (next(layer.id for layer in ts.layers if layer.name == name) for name in ("Rim", "Dabs"))
    mask = next(layer for layer in ts.layers if layer.id == rim).masks[-1]
    mask, key = mask.id, mask.stroke_key

    def pair():
        bridge.session = sessions.Session(bpy.context, {"SET", "SCENE"}, ts.id)
        return bridge.session.made

    def remove(identifier):
        return dict(summary="Start again", operations=[{"op": "remove", "layer": identifier}])

    try:
        assert {mask, dabs} <= pair()
        count = len(marks)
        ok("paint_strokes", id=mask, mask_layer=rim, strokes=strokes)
        assert len(marks) == count + 1 and marks[-1].layer_key == key and mask in pair()
        for identifier in (rim, dabs):
            ok("edit_stack", **remove(identifier))
            ok("undo_change")
        # One stroke the artist reshapes makes the whole mask theirs, and only that mask.
        painted = next(stroke for stroke in marks if stroke.layer_key == key)
        radius, painted.radius = painted.radius, 0.2
        assert mask not in pair() and dabs in bridge.session.made
        refused("artist painted or locked", "edit_stack", **remove(rim))
        refused("start with new:", "paint_strokes", id=mask, mask_layer=rim, strokes=strokes)
        painted.radius = radius
        assert mask in pair()
        # So does a stroke of their own beside the assistant's.
        added = marks.add()
        added.id, added.layer_key = "artist-stroke", next(layer.stroke_key for layer in ts.layers if layer.id == dabs)
        assert dabs not in pair()
        refused("artist painted or locked", "edit_stack", **remove(dabs))
        marks.remove(len(marks) - 1)
        assert dabs in pair()
        ok("edit_stack", **remove(dabs))
        ok("edit_stack", **remove(rim))
    finally:
        bridge.session = first
    assert not {rim, dabs} & {layer.id for layer in ts.layers}


def respect(ts):
    """The artist's own painting and locks survive whatever is asked."""
    layer = layer_stack.add(ts, "PAINT", "Artist paint")
    identifier = layer.id
    refused("artist painted or locked", "edit_stack", summary="x", operations=[{"op": "remove", "layer": "Artist paint"}])
    refused("artist painted or locked", "edit_stack", summary="x", operations=[{"op": "set", "layer": identifier, "values": {"opacity": 0.1}}])
    refused("the artist painted this layer", "paint_strokes", id="new:over", mask_layer="Artist paint", strokes=[
        {"points": [[0, -1, 0.1], [0, -1, 0.3]], "radius": 0.08}])
    assert any(item.id == identifier for item in ts.layers)
    refused("changed since", "undo_change")


def library(ts):
    found = ok("search_library", query="rust")["assets"]
    assert found and ok("search_library", asset_id=found[0]["id"])["id"] == found[0]["id"]
    # The library opens with its 50 materials, each with the master controls it answers to.
    listed = ok("search_library", kind="material", limit=80)
    assert listed["total"] == 50 and len(listed["assets"]) == 50, listed["total"]
    assert all(a["id"].startswith("material:") and a["controls"] for a in listed["assets"])
    found = ok("search_library", kind="effect", limit=80)
    effects = found["assets"]
    assert effects and all(a["id"].startswith("effect:") for a in effects)
    # An effect says how much of it shows before anyone turns it, and the answer how to turn it.
    amounts = {a["id"].partition(":")[2]: a.get("amount") for a in effects}
    assert amounts["Dust"] == 0.4 and amounts["Edge Wear"] == 0.26, amounts
    # A procedural, picture or baked mask does not read an amount, so its effect lists none.
    assert amounts["Fingerprints"] is None and amounts["Scratches"] is None, amounts
    assert amounts["Damaged Bevel"] is None, amounts
    assert "values: {amount" in found["effects"] and "values: {opacity" in found["effects"]
    assert "values: {black: 0.3}" in found["effects"], found["effects"]
    assert "effects" not in listed, listed.get("effects")
    assert len(ok("search_library", limit=3)["assets"]) == 3
    count = len(ts.layers)
    # Library assets are built the artist's way, by edit_stack. The old command says so.
    refused("add_asset", "author_material", summary="Smart material", commands=[
        {"op": "insert_asset", "id": "new:dust", "asset_id": "effect:Dust"}])
    ok("edit_stack", summary="Dust", operations=[
        {"op": "add_asset", "id": "new:dust", "asset": "effect:Dust"}])
    assert len(ts.layers) == count + 1
    ok("edit_stack", summary="Tune", operations=[{"op": "set", "layer": "new:dust", "values": {"opacity": 0.5}}])
    # Turned as the library says: through the amount of its mask.
    ok("edit_stack", summary="Thin", operations=[
        {"op": "set", "layer": "new:dust", "mask": "Dust", "values": {"amount": 0.1}}])
    assert abs(ts.layers[-1].masks[0].amount - 0.1) < 1e-6, ts.layers[-1].masks[0].amount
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
    # The check is of the set: whatever is active in the artist's scene is not its subject.
    checked = ok("run_action", action="bake_doctor", values={"action": "CHECK"})
    assert "active_object" not in checked and checked["checks"], checked
    # An action run on a named object says which.
    named = ok("run_action", action="bake_doctor", values={"action": "CHECK"}, object="Crate")
    assert named["active_object"] == "Crate", named
    refused("choose one of", "run_action", action="director_run")


def smart(ts):
    """Library smart materials through edit_stack: built as the Layers panel builds them."""
    from open_painter.smart_materials.catalog import CATALOG
    from open_painter.studio import scene_tools
    from open_painter.studio.tools import message

    def edit(summary, *operations):
        return ok("edit_stack", summary=summary, operations=list(operations))

    def controls(alias):
        return {item["name"]: item for item in ok("get_material", layer=alias)["controls"]}

    grain = next(l for l in CATALOG["Worn Leather"]["layers"] if l["name"] == "Leather grain relief")

    def grain_scales():
        # The grain is an image: how often it repeats is its projection's scale, here as a
        # multiple of the recipe's own.
        return sorted(
            prop.scale[0] / grain["generated_source"]["scale"][0]
            for layer in ts.layers if layer.name == "Leather grain relief"
            for prop in layer.channels if prop.channel == "BASE_COLOR" and prop.detail_image
        )

    leather = {"op": "add_asset", "id": "new:leather", "asset": "material:Worn Leather"}
    count = len(ts.layers)
    refused("no library asset", "edit_stack", summary="x", operations=[{**leather, "asset": "material:Nope"}])
    refused("no control shine", "edit_stack", summary="x", operations=[{**leather, "controls": {"Shine": 1}}])
    refused("from 0 to 1", "edit_stack", summary="x", operations=[{**leather, "controls": {"Creases": 4}}])
    refused("has none. turn it after adding it", "edit_stack", summary="x", operations=[
        {"op": "add_asset", "id": "new:e", "asset": "effect:Dust", "controls": {"Amount": 1}}])
    refused("0.01 to 100", "edit_stack", summary="x", operations=[{**leather, "scale": 0}])
    refused("outside -360 to 360", "edit_stack", summary="x", operations=[{**leather, "turn": 400}])
    refused("controls: expected an object", "edit_stack", summary="x", operations=[{**leather, "controls": 1}])
    # No control named is no control changed.
    edit("As it comes", {**leather, "controls": {}})
    ok("undo_change")
    assert len(ts.layers) == count, len(ts.layers)
    # A later step that fails takes the material built before it away again.
    refused("no library asset", "edit_stack", summary="x", operations=[
        leather, {"op": "add_asset", "id": "new:b", "asset": "material:Nope"}])
    assert len(ts.layers) == count, "a refused edit left layers behind"

    # The layer the artist has selected stays selected, though a material is built on top.
    ts.active_layer = 1
    chosen = ts.layers[1].id
    made = edit(
        "Leather grip",
        {"op": "add_layer", "id": "new:grip", "name": "Grip", "kind": "FOLDER"},
        {**leather, "parent": "new:grip", "controls": {"leather color": "#33261d", "Creases": 0.4}},
    )
    assert {"new:grip", "new:leather"} <= set(made["new"]), made
    assert ts.layers[ts.active_layer].id == chosen, ts.layers[ts.active_layer].name
    folder = next(layer for layer in ts.layers if layer.name == "Worn Leather")
    grip = next(layer for layer in ts.layers if layer.name == "Grip")
    assert folder.module_source == "catalog:Worn Leather" and folder.parent_id == grip.id
    seen = controls("new:leather")
    assert seen["Leather Color"]["value"] == "#33261d" and seen["Creases"]["value"] == 0.4, seen
    assert seen["Grain Relief"]["kind"] == "multiplier" and seen["Leather Roughness"]["range"][1] <= 1
    listed = next(layer for layer in ok("get_material")["layers"] if layer["name"] == "Worn Leather")
    assert listed["asset"] == "material:Worn Leather" and listed["alias"] == "new:leather", listed

    # A triplanar pattern repeats per scene unit: it is fitted to the model, then to the caller.
    fit = scene_tools.fit(ts)
    assert abs(fit - 1) > 0.1 and abs(grain_scales()[0] - fit) < 1e-4, (grain_scales(), fit)
    edit("Finer leather", {"op": "add_asset", "id": "new:fine", "asset": "material:Worn Leather", "scale": 2})
    coarse, fine = grain_scales()
    assert abs(fine / coarse - 2) < 1e-4, (coarse, fine)
    ok("undo_change")
    assert len(grain_scales()) == 1

    edit("Fewer creases", {"op": "set", "layer": "new:leather", "controls": {"CREASES": 0.1}})
    assert controls("new:leather")["Creases"]["value"] == 0.1
    ok("undo_change")
    assert controls("new:leather")["Creases"]["value"] == 0.4

    # What a physically based review finds: a black nothing real has, then nothing to report.
    grants = set(bridge.session.grants)
    bridge.session.grants.add("VIEWS")
    measure = dict(channels=["BASE_COLOR", "ROUGHNESS", "METALLIC"], size="128")
    edit("Too dark", {"op": "set", "layer": "new:leather", "controls": {"Leather Color": "#050505"}})
    found = ok("measure_material", **measure)["checks"]
    assert any("darker than sRGB 30" in line for line in found), found
    ok("undo_change")
    assert not any("darker than sRGB 30" in line for line in ok("measure_material", **measure)["checks"])
    # The limit itself is the black of paint and rubber: no finding. One step below it is.
    black = {"op": "add_layer", "id": "new:black", "name": "Black paint",
             "channels": {"BASE_COLOR": "#1e1e1e", "ROUGHNESS": 0.5, "METALLIC": 0}}
    edit("Black paint", black)
    assert not any("darker than sRGB 30" in line for line in ok("measure_material", **measure)["checks"])
    edit("Blacker", {"op": "set", "layer": "new:black", "channel": "BASE_COLOR", "values": {"color": "#1d1d1d"}})
    assert any("darker than sRGB 30" in line for line in ok("measure_material", **measure)["checks"])
    edit("Clean up", {"op": "remove", "layer": "new:black"})
    # A middle metallic across a quarter of the surface is a finding, and it names the masked
    # layers it lies under: the folder of the body and the layer itself, not the plate.
    edit("Half metal",
         {"op": "add_layer", "id": "new:half", "name": "Half metal",
          "channels": {"BASE_COLOR": "#909090", "ROUGHNESS": 0.5, "METALLIC": 0.5}},
         {"op": "add_mask", "id": "new:half_mask", "layer": "new:half",
          "values": {"source": "MESH", "mesh": {"kind": "ATTRIBUTE", "attribute": "op_tag_body"}}})
    # A layer that is switched off holds nothing, whatever its mask covers, and a layer inside
    # a folder is not named beside the folder that holds it.
    body = {"source": "MESH", "mesh": {"kind": "ATTRIBUTE", "attribute": "op_tag_body"}}
    edit("Switched off, and one inside",
         {"op": "add_layer", "id": "new:off", "name": "Switched off", "channels": {"ROUGHNESS": 0.9}},
         {"op": "add_mask", "id": "new:off_mask", "layer": "new:off", "values": body},
         {"op": "set", "layer": "new:off", "values": {"visible": False}},
         {"op": "add_layer", "id": "new:inner", "name": "Inside the body", "parent": "new:body",
          "channels": {"ROUGHNESS": 0.6}},
         {"op": "add_mask", "id": "new:inner_mask", "layer": "new:inner", "values": body})
    checked = ok("measure_material", **measure)
    found = next(line for line in checked["checks"] if "between 0.3 and 0.7" in line)
    assert found.endswith(" It lies under Body (100%) and Half metal (100%)."), found
    assert checked["channels"]["METALLIC"]["middle"] >= 0.25, checked["channels"]["METALLIC"]
    # The findings are of the stack as it is, also when a layer is compared with itself hidden.
    assert found in ok("measure_material", **measure, layer="new:half")["checks"]
    # Metal under a thin film of grime sits above the middle: in-between, and no finding.
    edit("A film over metal", {"op": "set", "layer": "new:half", "channel": "METALLIC", "values": {"value": 0.85}})
    checked = ok("measure_material", **measure)
    assert not any("Metallic" in line for line in checked["checks"]), checked["checks"]
    spread = checked["channels"]["METALLIC"]
    assert spread["middle"] < 0.25 <= spread["intermediate"], spread
    edit("Clean up", *({"op": "remove", "layer": name} for name in ("new:half", "new:off", "new:inner")))
    bridge.session.grants = grants

    # Resizing a deep stack to a heavy size moves it to the CPU evaluator unless told otherwise.
    heavy, backend = scene_tools.HEAVY_SIDE, ts.preview_backend
    scene_tools.HEAVY_SIDE = 1024
    try:
        ok("configure_texture_set", evaluation="LIVE")
        assert len(ts.layers) > scene_tools.HEAVY_LAYERS
        resized = ok("configure_texture_set", resolution="1024")
        assert resized["texture_set"]["evaluation"] == "CPU" and "CPU evaluator" in resized["note"], resized
        ok("configure_texture_set", resolution="512", evaluation="LIVE")
        chosen = ok("configure_texture_set", resolution="1024", evaluation="LIVE")
        assert chosen["texture_set"]["evaluation"] == "LIVE" and "note" not in chosen
    finally:
        scene_tools.HEAVY_SIDE = heavy
        ok("configure_texture_set", resolution="512", evaluation=backend)

    edit("Clean up", {"op": "remove", "layer": "new:grip"})
    assert len(ts.layers) == count, (len(ts.layers), count)

    # The playbook, the next step and what an assistant may read of a failure.
    guide = ok("describe_fields", topic="workflow")
    numbers = [step["step"].partition(".")[0] for step in guide["steps"]]
    assert numbers == [str(n + 1) for n in range(9)] and guide["quality"] and guide["pitfalls"], numbers
    status = ok("connection_status")
    assert status["next"] and "workflow" in status["guide"], status
    for plain in (
        "Shader texture budget exceeded: procedural/image/scene inputs, and/or 0.5/1.25",
        "Set layer/mask values with describe_fields topic values.opacity",
        "edge wear/dirt/dust masks need settings.mean_curvature_distance",
        "See https://openpainter.dev/docs/mcp for help",
        "2026/12/23 is a date and 1/2/3 a count",
    ):
        assert message(plain) == plain, message(plain)
    for secret in (
        "/Users/me/work/secret.png", r"C:\Users\me\work\x.blend", "~/work/model/y.exr",
        "textures/wood/z.png",
        # Folders with spaces, a path without a file name, a variable for the home folder,
        # a relative path that still names it, a network share and Blender's own "//".
        "/Users/me/My Project/secret file.png", r"C:\Users\me\My Documents\x.blend",
        "/Volumes/Work/projects/thing", "$HOME/work/file", "${HOME}/x.png", "~/Desktop",
        r"%USERPROFILE%\work\x.blend", "build_v2/Users/me/x", r"\\server\share\x.png",
        "//textures/wood grain/z.png", "file:///Users/me/x.png",
        # The add-on's own files, and the folder Blender keeps them in on a Mac.
        "/Users/me/Library/Application Support/Blender/5.2/materials/My rust v1.openpaintmaterial",
        "/Users/me/Library/Application Support/Blender/5.2/materials",
    ):
        assert message(f"Cannot read {secret} here") == "Cannot read (a local file) here", message(secret)


def bare(ts):
    """A mesh without UVs gets them, packed into one layout, with a health report."""

    def cube(name, half, mapped):
        corners = [(x, y, z) for x in (-half, half) for y in (-half, half) for z in (-half, half)]
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(corners, [], faces)
        if mapped:
            mesh.uv_layers.new(name="UVMap")
        obj = bpy.data.objects.new(name, mesh)
        obj.location = (6, 0, half)
        bpy.context.scene.collection.objects.link(obj)
        return obj

    small, mapped = cube("Bare", 0.1, False), cube("Mapped", 0.1, True)
    bpy.context.view_layer.update()
    one = [{"name": "Bare"}]
    refused("unwrap true", "create_texture_set", name="Bare", resolution="512", objects=one)
    refused("of their own", "create_texture_set", name="Mix", resolution="512", unwrap=True,
            objects=[*one, {"name": "Mapped"}])
    assert not small.data.uv_layers and len(bpy.context.scene.open_painter.texture_sets) == 1
    made = ok("create_texture_set", name="Bare", resolution="512", unwrap=True, objects=one)
    assert made["unwrapped"] == {"Bare": "face angle"} and len(small.data.uv_layers) == 1, made
    density = made["texel_density"]
    assert density["uv_space_used"] > 0.3, density
    assert abs(density["at_4096"] - density["texels_per_metre"] * 8) <= 4, density
    assert made["model_size_m"] == 0.2 and "note" in made, made
    # The advice names the size where detail can be judged, and that the bake follows it.
    advice = density["advice"]
    assert "Block in at 512, then judge detail at 4096" in advice and "bake again" in advice, advice
    assert "sets of their own" not in advice, advice   # one mesh cannot be split
    # A model of several meshes that needs 4096 can reach the same detail with more, smaller sets.
    for index in range(8):
        block = cube(f"Block{index}", 0.1, False)
        block.location = (12 + 0.2 * (index & 1), 0.2 * (index >> 1 & 1), 0.1 + 0.2 * (index >> 2))
    bpy.context.view_layer.update()
    blocks = ok("create_texture_set", name="Blocks", resolution="512", unwrap=True,
                objects=[{"name": f"Block{index}"} for index in range(8)])
    advice = blocks["texel_density"]["advice"]
    assert "judge detail at 4096" in advice and "sets of their own" in advice, blocks["texel_density"]
    # A small prop is dense enough to ship at 512 and still few texels long: it is told how
    # close a render may go, not to work at 4096.
    cube("Tiny", 0.01, False).location = (20, 0, 0.01)
    bpy.context.view_layer.update()
    tiny = ok("create_texture_set", name="Tiny", resolution="512", unwrap=True, objects=[{"name": "Tiny"}])
    advice, per_metre = tiny["texel_density"]["advice"], tiny["texel_density"]["texels_per_metre"]
    assert per_metre >= 2048 and "more than most games give a prop" in advice, tiny["texel_density"]
    assert f"span {round(960 / per_metre, 2)} m" in advice and "configure_texture_set" not in advice, advice
    ok("configure_texture_set", texture_set="Bare")
    # Reading the set states the same density, for a session that did not create it.
    assert ok("get_material")["texture_set"]["texels_per_metre"] == density["texels_per_metre"]
    # A session that may only edit is not sent to tools it cannot use.
    grants = set(bridge.session.grants)
    bridge.session.grants = {"SET"}
    step = ok("connection_status")["next"]
    assert "search_library" in step and "Set up this scene" in step and "tag_parts" not in step, step
    bridge.session.grants = grants
    assert "tag_parts" in ok("connection_status")["next"]
    created = next(t for t in bpy.context.scene.open_painter.texture_sets if t.name == "Bare")
    # Relief depth is a scene length: 2.5% of the model, not the five centimetres of a big one.
    assert abs(created.height_distance - 0.005) < 1e-6, created.height_distance
    # So are the bake reaches: an edge 25 mm wide would cover this whole cube.
    assert abs(created.bake.mean_curvature_distance - 0.0025) < 1e-7, created.bake.mean_curvature_distance
    assert abs(created.bake.ray_distance - 0.01) < 1e-7 and abs(created.bake.cage_extrusion - 0.01) < 1e-7
    assert mapped.data.uv_layers.active.data and not any(
        ref.object == mapped for ref in created.assignments)


def sized(ts):
    """A library material is the same picture on a model a tenth of the size, its controls too."""
    from mathutils import Matrix

    from open_painter.smart_materials import modules
    from open_painter.studio import scene_tools

    def edit(summary, *operations):
        return ok("edit_stack", summary=summary, operations=list(operations))

    def controls(alias):
        return {item["name"]: item for item in ok("get_material", layer=alias)["controls"]}

    def look(target):
        return np.concatenate([channel(target, name)[..., :3] for name in ("BASE_COLOR", "ROUGHNESS")])

    def apart(a, b):
        return float(np.abs(a - b).mean())

    project = bpy.context.scene.open_painter
    small = next(t for t in project.texture_sets if t.name == "Bare")
    ok("configure_texture_set", texture_set=small.id)
    assert bridge.session.current == small.id and abs(scene_tools.fit(small) - 10) < 1e-6
    # Ten times the small cube about the world origin, with its UVs: a texel of one and of the
    # other sees the same place of a pattern that is sized to its model.
    source = bpy.data.objects["Bare"]
    mesh = source.data.copy()
    mesh.materials.clear()
    mesh.transform(Matrix.Scale(10, 4))
    large = bpy.data.objects.new("Large", mesh)
    large.location = [10 * value for value in source.location]
    bpy.context.scene.collection.objects.link(large)
    bpy.context.view_layer.update()

    zinc = {"op": "add_asset", "asset": "material:Galvanized Steel", "seed": 3}
    # A set made in Blender holds the relief depth drawn for two metres. The first material
    # sizes it, though the recipe finds its own value there and writes nothing.
    small.height_distance = 0.05
    edit("Zinc", {**zinc, "id": "new:zinc"})
    assert abs(small.height_distance - 0.005) < 1e-6, small.height_distance
    near = look(small)
    ok("create_texture_set", name="Large", resolution="512", objects=[{"name": "Large"}])
    # A new set can move the others in memory: both are looked up again.
    small, big = (next(t for t in project.texture_sets if t.name == name) for name in ("Bare", "Large"))
    assert bridge.session.current == big.id and abs(scene_tools.fit(big) - 1) < 1e-6
    edit("Zinc", {**zinc, "id": "new:zinc_large"})
    same = apart(near, look(big))
    assert near[..., 0].std() > 0.01 and same < 2e-3, (near[..., 0].std(), same)
    # Twice as fine is another picture, so the comparison above can fail.
    edit("Finer", {**zinc, "id": "new:zinc_fine", "scale": 2})
    other = apart(near, look(big))
    assert other > 10 * same + 0.005, (other, same)
    ok("undo_change")

    # A pattern control counts from the fitted size: 1 on both models, and 2 is the same change.
    assert controls("new:zinc_large")["Spangle Scale"]["value"] == 1.0
    edit("Finer spangles", {"op": "set", "layer": "new:zinc_large", "controls": {"Spangle Scale": 2}})
    far = look(big)
    assert apart(near, far) > 10 * same + 0.005
    ok("configure_texture_set", texture_set="Bare")
    assert controls("new:zinc")["Spangle Scale"]["value"] == 1.0, controls("new:zinc")
    edit("Finer spangles", {"op": "set", "layer": "new:zinc", "controls": {"Spangle Scale": 2}})
    assert controls("new:zinc")["Spangle Scale"]["value"] == 2.0
    assert apart(look(small), far) < 2e-3, apart(look(small), far)

    # Blender's own slider counts from the drawn size and stops at 32. A value past its end is
    # kept when the artist moves another slider of the material.
    edit("Finest", {"op": "set", "layer": "new:zinc", "controls": {"Spangle Scale": 4}})
    folder = next(layer for layer in small.layers if layer.name == "Galvanized Steel")
    values = list(folder.master_scale)
    assert abs(values[0] - 40) < 1e-3, values
    values[1] = 0.5
    folder.master_scale = values
    seen = controls("new:zinc")
    assert seen["Spangle Scale"]["value"] == 4.0 and seen["Spangle Relief"]["value"] == 0.5, seen

    # A procedural repeats its own scale times its projection's: twice as fine is twice.
    ok("configure_texture_set", texture_set="Large")
    edit("Chrome", {"op": "add_asset", "id": "new:chrome", "asset": "material:Polished Chrome", "scale": 2})
    folder = next(layer for layer in big.layers if layer.name == "Polished Chrome")
    drawn = {layer["name"]: layer for layer in modules.read_base(folder.module_id, folder.module_version)}
    mask = next(layer for layer in big.layers if layer.name == "Fingerprints").masks[0]
    was = drawn["Fingerprints"]["masks"][0]
    assert mask.source == "PROCEDURAL" and was["source"] == "PROCEDURAL"
    repeats = mask.noise_scale * mask.scale[0] / (was["noise_scale"] * was["scale"][0])
    assert abs(repeats - 2) < 1e-4, repeats
    assert controls("new:chrome")["Fingerprint Scale"]["value"] == 2.0


def box(name, half, at, seams=False):
    corners = [(x * half[0], y * half[1], z * half[2]) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(corners, [], faces)
    if seams:
        mesh.edges.foreach_set("use_seam", [True] * len(mesh.edges))
    obj = bpy.data.objects.new(name, mesh)
    obj.location = at
    bpy.context.scene.collection.objects.link(obj)
    return obj


def quads(obj):
    """Every face as (its UV corners, UV area over surface area)."""
    uv = np.array([loop.uv[:] for loop in obj.data.uv_layers.active.data])
    found = []
    for polygon in obj.data.polygons:
        corners = uv[list(polygon.loop_indices)]
        x, y = corners[:, 0], corners[:, 1]
        area = abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2
        found.append((corners, area / polygon.area))
    return found


def apart(a, b):
    """Two convex faces share no UV space: an edge of one separates them."""
    for shape in (a, b):
        for start, end in zip(shape, np.roll(shape, -1, axis=0)):
            normal = np.array([end[1] - start[1], start[0] - end[0]])
            one, other = a @ normal, b @ normal
            if one.max() <= other.min() + 1e-6 or other.max() <= one.min() + 1e-6:
                return True
    return False


def face_sides(obj, polygon):
    """The lengths of a quad's first two edges, as long as the scene shows them."""
    world = np.array(obj.matrix_world)[:3, :3]
    points = np.array([obj.data.vertices[index].co[:] for index in polygon.vertices]) @ world.T
    return float(np.linalg.norm(points[1] - points[0])), float(np.linalg.norm(points[2] - points[1]))


def own_layout(obj, scale=1.0, shift=(0.0, 0.0), name="UVMap", even=True):
    """The mesh's six faces in a grid of three by two that fills the UV square.

    Even: every face in its own proportions, all at one scale. Otherwise every face fills its
    cell, as on a cube that was scaled into this box.
    """
    layer = obj.data.uv_layers.new(name=name)
    sides = [face_sides(obj, polygon) for polygon in obj.data.polygons]
    unit = 0.9 / max(max(width for width, _ in sides) * 3, max(height for _, height in sides) * 2)
    for polygon, (width, height) in zip(obj.data.polygons, sides):
        column, row = polygon.index % 3, polygon.index // 3
        w, h = (width * unit * 3, height * unit * 2) if even else (0.9, 0.9)
        for loop, (u, v) in zip(polygon.loop_indices, ((0, 0), (1, 0), (1, 1), (0, 1))):
            layer.data[loop].uv = (
                (column + 0.05 + w * u) / 3 * scale + shift[0],
                (row + 0.05 + h * v) / 2 * scale + shift[1],
            )


def stored(obj, name):
    values = np.empty(len(obj.data.loops) * 2, np.float32)
    obj.data.uv_layers[name].data.foreach_get("uv", values)
    return values


def uv_maps(obj):
    return [(layer.name, layer.active_render) for layer in obj.data.uv_layers]


def places(obj):
    values = np.empty(len(obj.data.vertices) * 3, np.float32)
    obj.data.vertices.foreach_get("co", values)
    return values


def corner_normals(obj):
    values = np.empty(len(obj.data.loops) * 3, np.float32)
    obj.data.corner_normals.foreach_get("vector", values)
    return values


def laid(obj):
    """Every quad of a box as (UV corners, texture per surface, stretch), on the shape the scene
    shows: the stretch is how many times more texture the face gets one way than the other."""
    uv = np.array([loop.uv[:] for loop in obj.data.uv_layers.active.data])
    found = []
    for polygon in obj.data.polygons:
        corners = uv[list(polygon.loop_indices)]
        width, height = face_sides(obj, polygon)
        along, across = corners[1] - corners[0], corners[2] - corners[1]
        # A box face stays a rectangle in a layout that follows it.
        lean = abs(float(along @ across)) / max(float(np.linalg.norm(along) * np.linalg.norm(across)), 1e-12)
        rates = sorted((np.linalg.norm(along) / width, np.linalg.norm(across) / height))
        found.append((corners, rates[0] * rates[1], rates[1] / max(rates[0], 1e-12), lean))
    return found


def one_layout(objects, count):
    """Every face inside the UV square, none over another, at one texel density, unstretched."""
    faces = [face for obj in objects for face in laid(obj)]
    assert len(faces) == count, len(faces)
    for corners, _, stretch, lean in faces:
        assert corners.min() >= -1e-6 and corners.max() <= 1 + 1e-6, corners
        assert stretch < 1.02 and lean < 0.01, (stretch, lean)
    for index, (a, *_) in enumerate(faces):
        for b, *_ in faces[index + 1:]:
            assert apart(a, b), (a, b)
    density = np.array([rate for _, rate, _, _ in faces])
    assert density.min() > 0 and density.max() / density.min() < 1.03, density


def unwrapping(ts):
    """Bare meshes share one layout at one density, seams are cut, and the selection is kept."""
    wide, narrow = box("Wide", (0.4, 0.2, 0.1), (9, 0, 0.1)), box("Narrow", (0.1, 0.1, 0.1), (9, 1, 0.1))
    cut = box("Cut", (0.1, 0.1, 0.1), (9, 2, 0.1), seams=True)
    locked = box("Locked", (0.1, 0.1, 0.1), (9, 3, 0.1))
    locked.hide_select = True
    bpy.context.view_layer.update()
    # What the artist has selected and active is theirs, before and after.
    crate = bpy.data.objects["Crate"]
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj == crate)
    bpy.context.view_layer.objects.active = crate
    count = len(bpy.context.scene.open_painter.texture_sets)

    # A mesh that cannot enter Edit Mode stops the unwrap, and nothing of it stays.
    refused("could not be unwrapped", "create_texture_set", name="No", resolution="512", unwrap=True,
            objects=[{"name": "Narrow"}, {"name": "Locked"}])
    assert not narrow.data.uv_layers and not locked.data.uv_layers
    assert len(bpy.context.scene.open_painter.texture_sets) == count

    made = ok("create_texture_set", name="Kit", resolution="512", unwrap=True,
              objects=[{"name": "Wide"}, {"name": "Narrow"}, {"name": "Cut"}])
    assert made["unwrapped"] == {"Wide": "face angle", "Narrow": "face angle", "Cut": "seams"}, made
    assert bpy.context.view_layer.objects.active == crate
    assert [obj.name for obj in bpy.context.view_layer.objects if obj.select_get()] == ["Crate"]
    assert all(obj.mode == "OBJECT" for obj in (wide, narrow, cut))
    faces = [face for obj in (wide, narrow, cut) for face in quads(obj)]
    assert len(faces) == 18
    # One layout for all three: every face inside the square, none over another.
    for corners, _ in faces:
        assert corners.min() >= -1e-6 and corners.max() <= 1 + 1e-6, corners
    for index, (a, _) in enumerate(faces):
        for b, _ in faces[index + 1:]:
            assert apart(a, b), (a, b)
    # One texel density: a face of the wide box gets as much texture per area as the small ones.
    density = np.array([ratio for _, ratio in faces])
    assert density.min() > 0 and density.max() / density.min() < 1.02, density
    assert made["texel_density"]["uv_space_used"] > 0.3, made["texel_density"]

    # A rule names the set's objects by pattern: an asset of dozens of objects named by what
    # they are takes a few rules. A name that is an object's own is that object, whatever it holds.
    names = ("Tune0", "Tune1", "Latch", "Tune*")
    made = {name: box(name, (0.1, 0.1, 0.1), (9, 5 + index, 0.1)) for index, name in enumerate(names)}
    bpy.context.view_layer.update()
    ok("create_texture_set", name="Named", resolution="512", unwrap=True, objects=[{"name": name} for name in names])
    tagged = ok("tag_parts", tags=[
        {"name": "knobs", "rules": [{"object": "Tune?"}]},
        {"name": "ends", "rules": [{"object": "L*h"}]},
        {"name": "inside", "rules": [{"object": "*atc*"}]},
        {"name": "rest", "rules": [{"object": "*"}, {"object": "T*", "exclude": True}]},
        {"name": "exact", "rules": [{"object": "Tune*"}]},
    ])["tags"]
    assert {name: found["objects"] for name, found in tagged.items()} == dict(
        knobs=["Tune0", "Tune1", "Tune*"], ends=["Latch"], inside=["Latch"], rest=["Latch"], exact=["Tune*"],
    ), tagged
    assert all(item.value for item in made["Tune*"].data.attributes["op_tag_exact"].data)
    assert not any(item.value for item in made["Tune0"].data.attributes["op_tag_exact"].data)
    refused("has a name like *Knob*", "tag_parts", tags=[{"name": "k", "rules": [{"object": "*Knob*"}]}])
    refused("Knob is not assigned", "tag_parts", tags=[{"name": "k", "rules": [{"object": "Knob"}]}])
    # Only * and ? are wildcards: the rest of a name is taken as written. A ? is one character,
    # and a pattern is the whole name.
    for pattern in ("[T]une?", "Tun?", "une?"):
        refused(f"has a name like {pattern}", "tag_parts", tags=[{"name": "k", "rules": [{"object": pattern}]}])


def packing(ts):
    """Meshes that were each laid out on their own get one layout, in a UV map of the add-on's."""
    from open_painter.baking import doctor
    from open_painter.studio import scene_tools

    maps = uv_maps
    # A book out of a kit: each piece fills the UV square by itself, in its own proportions.
    cover, leaves = box("Cover", (0.4, 0.3, 0.02), (12, 0, 0.1)), box("Leaves", (0.38, 0.28, 0.1), (12, 1, 0.1))
    foil = box("Foil", (0.2, 0.04, 0.002), (12, 2, 0.1))
    book = (cover, leaves, foil)
    own_layout(cover)
    # The artist is editing another UV map of the leaves, an empty one that comes first. The
    # set reads the one the mesh renders with, and so does the pack.
    leaves.data.uv_layers.new(name="Scratch", do_init=False)
    own_layout(leaves, 0.9, (0.05, 0.03))
    leaves.data.uv_layers["UVMap"].active_render = True
    leaves.data.uv_layers.active = leaves.data.uv_layers["Scratch"]
    # The foil has a spare map after the one it renders with.
    own_layout(foil, 0.8, (0.11, 0.07))
    foil.data.uv_layers.new(name="Spare", do_init=False)
    foil.data.uv_layers["UVMap"].active_render = True
    foil.data.uv_layers.active = foil.data.uv_layers["UVMap"]
    kept = {obj.name: maps(obj) for obj in book}
    assert not stored(leaves, "Scratch").any() and kept["Leaves"] == [("Scratch", False), ("UVMap", True)], kept
    assert kept["Foil"] == [("UVMap", True), ("Spare", False)], kept
    crate = bpy.data.objects["Crate"]
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj == crate)
    bpy.context.view_layer.objects.active = crate
    bpy.context.view_layer.update()

    made = ok("create_texture_set", name="Book", resolution="512", objects=[{"name": obj.name} for obj in book])
    warnings = made["uv_warnings"]
    # One finding with its remedy, not a line for every mesh that names all the others.
    assert warnings[0].startswith("3 meshes overlap one another in UV space (Cover, Foil, Leaves)"), warnings
    assert "configure_texture_set {pack: true}" in warnings[0], warnings
    assert not any("stretched" in line for line in warnings), warnings
    assert sum("overlap" in line for line in warnings) == 1 and "not selectable" not in str(warnings), warnings
    assert made["next"].startswith("configure_texture_set {pack: true} first"), made["next"]
    assert "uv_overlap" not in made, made
    book_set = next(t for t in bpy.context.scene.open_painter.texture_sets if t.name == "Book")
    before = {obj.name: stored(obj, "UVMap") for obj in book}

    # Layers follow the layout: with one in place the set is not laid out again.
    ok("edit_stack", summary="A first layer", operations=[
        {"op": "add_layer", "id": "new:early", "name": "Early", "channels": {"BASE_COLOR": "#808080"}}])
    # What else the refused call asked for is left undone with it.
    size = book_set.meters_per_world_unit, book_set.physical_space_status
    refused("before the first layer", "configure_texture_set", pack=True, resolution="1024",
            metres_per_unit=0.5, size_source="The artist")
    assert book_set.resolution == "512", book_set.resolution
    assert (book_set.meters_per_world_unit, book_set.physical_space_status) == size
    ok("edit_stack", summary="Clean up", operations=[{"op": "remove", "layer": "new:early"}])
    # A mesh that cannot enter Edit Mode stops it, and nothing of it stays.
    leaves.hide_select = True
    refused("could not be laid out", "configure_texture_set", pack=True)
    leaves.hide_select = False
    assert all(maps(obj) == kept[obj.name] for obj in book), [maps(obj) for obj in book]
    assert [obj.data.uv_layers.active.name for obj in book] == ["UVMap", "Scratch", "UVMap"]
    assert all(np.array_equal(stored(obj, "UVMap"), before[obj.name]) for obj in book)

    # A map baked before is of the old layout: the answer names it.
    ok("bake_maps", maps=["WORLD_NORMAL"])
    # Blender takes a minute to pack even these few islands by their outlines, and rectangles
    # lie no closer for it: they are packed by their boxes alone.
    packs, pack = [], scene_tools.pack_islands

    def watched(margin, boxes):
        packs.append(boxes)
        pack(margin, True)

    scene_tools.pack_islands = watched
    packed = ok("configure_texture_set", pack=True)
    assert packs == [True], packs
    assert packed["status"] == "Packed" and packed["uv_map"] == "Open Painter" and packed["meshes"] == 3, packed
    assert packed["bake_again"] == ["WORLD_NORMAL"] and "bake each one again" in packed["note"], packed
    assert "Their own UV maps are still in the file" in packed["note"], packed
    assert not any("overlap" in line for line in packed.get("uv_warnings", [])) and "uv_overlap" not in packed, packed
    assert "uv_stretch" not in packed and "unwrapped" not in packed, packed
    assert packed["texel_density"]["uv_space_used"] > 0.3, packed["texel_density"]
    # Each mesh renders with the new map and keeps its own, texel for texel.
    for obj in book:
        assert maps(obj) == [(name, False) for name, _ in kept[obj.name]] + [("Open Painter", True)], maps(obj)
        assert obj.data.uv_layers.active.name == "Open Painter" and obj.mode == "OBJECT"
        assert np.array_equal(stored(obj, "UVMap"), before[obj.name]), obj.name
    assert not stored(leaves, "Scratch").any()
    assert bpy.context.view_layer.objects.active == crate
    assert [obj.name for obj in bpy.context.view_layer.objects if obj.select_get()] == ["Crate"]
    # One layout: every face inside the square, none over another, at one texel density.
    faces = [face for obj in book for face in quads(obj)]
    assert len(faces) == 18
    for corners, _ in faces:
        assert corners.min() >= -1e-6 and corners.max() <= 1 + 1e-6, corners
    for index, (a, _) in enumerate(faces):
        for b, _ in faces[index + 1:]:
            assert apart(a, b), (a, b)
    density = np.array([ratio for _, ratio in faces])
    assert density.min() > 0 and density.max() / density.min() < 1.02, density
    # The set reads that layout: its own exact check finds nothing now, and a bake goes through.
    assert not [f.message for f in doctor.check_uvs(book_set) if f.severity == "WARNING"]
    assert ok("bake_maps", maps=["WORLD_NORMAL"])["status"] == "Baked"
    refused("already share one layout", "configure_texture_set", pack=True)
    # Nothing here is stretched: there is nothing to cut again.
    refused("nothing to cut again", "configure_texture_set", unwrap=True)
    assert [len(obj.data.uv_layers) for obj in book] == [2, 3, 3]

    # The boxes of triangles are half empty: those are packed by their outlines.
    for index, name in enumerate(("Shards", "Splinters")):
        mesh = bpy.data.meshes.new(name)
        corners = [(0.3 * i + x, y, 0) for i in range(6) for x, y in ((0, 0), (0.2, 0), (0, 0.2))]
        mesh.from_pydata(corners, [], [(i, i + 1, i + 2) for i in range(0, 18, 3)])
        layer = mesh.uv_layers.new(name="UVMap")
        for loop, (x, y, _) in enumerate(corners):
            layer.data[loop].uv = (0.05 + x / 2, 0.05 + y / 2)
        shard = bpy.data.objects.new(name, mesh)
        shard.location = (16, 5 + index, 0.1)
        bpy.context.scene.collection.objects.link(shard)
    bpy.context.view_layer.update()
    ok("create_texture_set", name="Glass", resolution="512", objects=[{"name": "Shards"}, {"name": "Splinters"}])
    packs.clear()
    ok("configure_texture_set", pack=True)
    assert packs[:2] == [True, False], packs
    scene_tools.pack_islands = pack

    # A mesh renders with one UV map: one that another set textures through another slot stays.
    two = box("Two", (0.1, 0.1, 0.1), (12, 3, 0.1))
    own_layout(two)
    for label in ("Two outside", "Two inside"):
        two.data.materials.append(bpy.data.materials.new(label))
    two.data.polygons[0].material_index = 1
    bpy.context.view_layer.update()
    ok("create_texture_set", name="Outside", resolution="512", objects=[{"name": "Two", "slot": 0}])
    ok("create_texture_set", name="Inside", resolution="512", objects=[{"name": "Two", "slot": 1}])
    refused("also textured by Outside", "configure_texture_set", pack=True)
    assert maps(two) == [("UVMap", True)], maps(two)
    # Faces in a slot that no set textures keep the artist's material, and its UVs with it.
    part = box("Part", (0.1, 0.1, 0.1), (12, 5, 0.1))
    own_layout(part)
    for label in ("Part body", "Part glass"):
        part.data.materials.append(bpy.data.materials.new(label))
    part.data.polygons[0].material_index = 1
    bpy.context.view_layer.update()
    ok("create_texture_set", name="Body", resolution="512", objects=[{"name": "Part", "slot": 0}])
    refused("slots that this set does not texture", "configure_texture_set", pack=True)
    refused("slots that this set does not texture", "configure_texture_set", unwrap=True)
    assert maps(part) == [("UVMap", True)], maps(part)
    # A part is listed and tagged by the faces the set textures: the glass face is not one.
    listed = ok("list_parts")
    assert listed["total"] == 1 and listed["parts"][0][:3] == ["Part", 0, 5], listed
    tagged = ok("tag_parts", tags=[{"name": "shell", "rules": [{"object": "Part"}]}])["tags"]
    assert tagged["shell"] == {"faces": 5, "objects": ["Part"]}, tagged
    assert [item.value for item in part.data.attributes["op_tag_shell"].data] == [False] + [True] * 5
    refused("no faces match", "tag_parts", tags=[
        {"name": "pane", "rules": [{"object": "Part", "facing": [-1, 0, 0], "angle": 10}]}])
    # A shell is a part by the faces of the set alone: of this lamp the lower half of the
    # housing. Its upper half and the lens, a shell of its own, are in another slot.
    ring = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    sides = [(i, (i + 1) % 4, 4 + (i + 1) % 4, 4 + i) for i in range(4)]
    upper = [tuple(index + 4 for index in face) for face in sides]
    housing = [(3, 2, 1, 0), *sides, *upper, (8, 9, 10, 11)]
    corners = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    lens = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh = bpy.data.meshes.new("Lamp")
    mesh.from_pydata(
        [(0.1 * x, 0.1 * y, 0.1 * level) for level in (-1, 0, 1) for x, y in ring]
        + [(0.05 * x, 0.05 * y, 0.3 + 0.05 * z) for x, y, z in corners],
        [],
        housing + [tuple(index + 12 for index in face) for face in lens],
    )
    lamp = bpy.data.objects.new("Lamp", mesh)
    lamp.location = (12, 6, 0.1)
    bpy.context.scene.collection.objects.link(lamp)
    bpy.context.view_layer.update()
    own_layout(lamp, scale=0.3)
    for label in ("Lamp housing", "Lamp lens"):
        lamp.data.materials.append(bpy.data.materials.new(label))
    for polygon in list(lamp.data.polygons)[5:]:
        polygon.material_index = 1
    bpy.context.view_layer.update()
    ok("create_texture_set", name="Housing", resolution="512", objects=[{"name": "Lamp", "slot": 0}])
    listed = ok("list_parts")
    assert listed["total"] == 1 and listed["parts"][0][:3] == ["Lamp", 0, 5], listed
    assert listed["parts"][0][3:] == [12, 6, 0.05, 0.2, 0.2, 0.1], listed
    refused("no faces match", "tag_parts", tags=[
        {"name": "lens", "rules": [{"object": "Lamp", "parts": ["1"]}]}])
    tagged = ok("tag_parts", tags=[{"name": "all", "rules": [{"object": "Lamp"}]}])["tags"]
    assert tagged["all"] == {"faces": 5, "objects": ["Lamp"]}, tagged
    assert [item.value for item in lamp.data.attributes["op_tag_all"].data] == [True] * 5 + [False] * 11
    # Blender keeps eight UV maps on a mesh.
    full = box("Full", (0.1, 0.1, 0.1), (12, 4, 0.1))
    for index in range(8):
        own_layout(full, name=f"Map {index}")
    bpy.context.view_layer.update()
    ok("create_texture_set", name="Full", resolution="512", objects=[{"name": "Full"}])
    refused("already has 8 UV maps", "configure_texture_set", pack=True)
    assert len(full.data.uv_layers) == 8


def imported(ts):
    """Meshes as downloaded files bring them: cut along their hard edges, in triangles, with
    copies stacked in UV space."""
    corners = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    cube = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    # A glTF file cuts a mesh along its hard edges: every face of this radio has vertices of its
    # own. Its parts are still the case and the knob, and the mesh stays as the file made it.
    case = [(0.2 * x, 0.1 * y, 0.1 * z) for x, y, z in corners]
    knob = [(0.03 * x, 0.03 * y - 0.14, 0.03 * z) for x, y, z in corners]
    mesh = bpy.data.meshes.new("Radio")
    mesh.from_pydata(
        [solid[index] for solid in (case, knob) for face in cube for index in face],
        [],
        [tuple(range(start, start + 4)) for start in range(0, 48, 4)],
    )
    radio = bpy.data.objects.new("Radio", mesh)
    radio.location = (12, 8, 0.1)
    bpy.context.scene.collection.objects.link(radio)
    bpy.context.view_layer.update()
    own_layout(radio, scale=0.3)
    before = places(radio)
    made = ok("create_texture_set", name="Radio", resolution="512", objects=[{"name": "Radio"}])
    assert "uv_shared" not in made, made
    listed = ok("list_parts")
    assert [row[:3] for row in listed["parts"]] == [["Radio", 0, 6], ["Radio", 1, 6]], listed
    assert listed["parts"][1][3:] == [12, 7.86, 0.1, 0.06, 0.06, 0.06], listed
    tagged = ok("tag_parts", tags=[{"name": "knob", "rules": [{"object": "Radio", "parts": ["1"]}]}])["tags"]
    assert tagged["knob"] == {"faces": 6, "objects": ["Radio"]}, tagged
    assert [item.value for item in radio.data.attributes["op_tag_knob"].data] == [False] * 6 + [True] * 6
    assert (len(mesh.vertices), len(mesh.edges)) == (48, 48) and np.array_equal(places(radio), before)
    # Copies that share their texels on purpose are no mistake to lay out again, also when a
    # file cut their quads along other diagonals.
    feet = [box(f"Foot {side}", (0.02, 0.02, 0.01), (12 + 0.1 * side, 10, 0.01)) for side in (1, 2)]
    for foot, method in zip(feet, ("FIXED", "ALTERNATE")):
        own_layout(foot)
        cut = bmesh.new()
        cut.from_mesh(foot.data)
        bmesh.ops.triangulate(cut, faces=cut.faces, quad_method=method)
        cut.to_mesh(foot.data)
        cut.free()
    diagonals = [{tuple(sorted(tuple(round(v, 4) for v in foot.data.uv_layers[0].data[i].uv) for i in p.loop_indices))
                  for p in foot.data.polygons} for foot in feet]
    assert not diagonals[0] & diagonals[1], "both feet were cut along the same diagonals"
    bpy.context.view_layer.update()
    made = ok("create_texture_set", name="Feet", resolution="512", objects=[{"name": foot.name} for foot in feet])
    assert "uv_overlap" not in str(made) and not any("overlap" in line for line in made.get("uv_warnings", [])), made
    assert made["uv_shared"].startswith("Foot 1, Foot 2: some of their faces lie exactly on others"), made
    assert "backwards" not in made["uv_shared"] and made["uv_shared"].endswith("{pack: true}."), made
    assert made["next"].startswith("list_parts"), made
    # One mesh whose second face is the first turned over: lettering reads backwards there, and
    # there is no other mesh to give texels of its own.
    mesh = bpy.data.meshes.new("Badge")
    mesh.from_pydata([(x, y, 0) for y in (0, 0.1) for x in (0, 0.1, 0.2)], [], [(0, 1, 4, 3), (1, 2, 5, 4)])
    layer = mesh.uv_layers.new(name="UVMap")
    for loop, uv in enumerate([(0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9), (0.9, 0.1), (0.1, 0.1), (0.1, 0.9), (0.9, 0.9)]):
        layer.data[loop].uv = uv
    badge = bpy.data.objects.new("Badge", mesh)
    badge.location = (12, 12, 0.1)
    bpy.context.scene.collection.objects.link(badge)
    bpy.context.view_layer.update()
    made = ok("create_texture_set", name="Badge", resolution="512", objects=[{"name": "Badge"}])
    assert made["uv_shared"].startswith("Badge: some of its faces lie exactly on others"), made
    assert made["uv_shared"].endswith("lettering reads backwards on a mirrored one."), made


def board(name, at):
    """An upright board of two halves, 0.2 by 0.2 m. The layout keeps the left half as it stands
    and lays the right half, an island of its own, on its side."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(
        [(x, 0, z) for z in (0, 0.2) for x in (-0.1, 0, 0.1)], [], [(0, 1, 4, 3), (1, 2, 5, 4)])
    layer = mesh.uv_layers.new(name="UVMap")
    upright = [(0.05, 0.05), (0.45, 0.05), (0.45, 0.85), (0.05, 0.85)]
    on_its_side = [(0.95, 0.05), (0.95, 0.45), (0.15, 0.45), (0.15, 0.05)]
    for loop, (u, v) in enumerate(upright + [(0.5 * u + 0.5, v + 0.5) for u, v in on_its_side]):
        layer.data[loop].uv = (u, v)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = at
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.update()
    return obj


def lines(pixels):
    """Which way the lines of a pattern run, in degrees counter-clockwise from right, 0 to 180.

    Smoothed first: between neighbouring texels a slanted fine line only shows as a step.
    """
    pixels, passes = pixels.astype(np.float64), 6
    for _ in range(passes):
        for axis in (0, 1):
            pixels = (np.roll(pixels, 1, axis) + 2 * pixels + np.roll(pixels, -1, axis)) / 4
    v, u = np.gradient(pixels[passes:-passes, passes:-passes])
    across = 0.5 * np.arctan2(2 * (u * v).mean(), (u * u).mean() - (v * v).mean())
    return float(np.degrees(across) + 90) % 180


def off(a, b):
    """The angle between two directions of lines, in degrees."""
    return abs((a - b + 90) % 180 - 90)


def patterns(ts):
    """A mask field does something or is refused, and an edit says how large its patterns are."""
    from open_painter.constants import PATTERN_CELLS
    from open_painter.evaluation import physical
    from open_painter.evaluation.mask_eval import evaluate_masks
    from open_painter.studio import mask_sources
    from open_painter.studio.values import editable, rna_of

    fields = {prop.identifier: prop for prop in editable(rna_of("OP_Mask"))}
    listed = mask_sources.EVERY.union(*mask_sources.READS.values()) | {"source"}
    assert listed == set(fields), sorted(listed ^ set(fields))
    ok("edit_stack", summary="Probe", operations=[
        {"op": "add_layer", "id": "new:probe", "name": "Probe", "channels": {"ROUGHNESS": 0.3}},
        {"op": "add_mask", "id": "new:cells", "layer": "new:probe", "values": {"source": "NOISE"}}])
    layer = next(item for item in ts.layers if item.name == "Probe")
    mask = layer.masks[0]
    picture = bpy.data.images.new("Probe picture", 16, 16)
    picture.pixels.foreach_set(np.random.default_rng(3).random(16 * 16 * 4, np.float32))
    mask.image, mask.map_type, mask.generator, mask.procedural = picture, "AO", "DIRT", "VORONOI"

    def drawn():
        return np.array(evaluate_masks(ts, layer, 32, 0, 32, {}, {}))

    def other(prop, value):
        """Another value the field accepts, or None for a field that holds a datablock or group."""
        if prop.type == "BOOLEAN":
            return not value
        if prop.type == "ENUM":
            return next(item.identifier for item in prop.enum_items if item.identifier != value)
        if prop.type == "STRING":
            return "FBM" if prop.identifier == "procedural" else "elsewhere"
        if prop.type in {"INT", "FLOAT"}:
            step = 1 if prop.type == "INT" else 0.37
            moved = [v + step if v + step <= prop.hard_max else v - step for v in (value if prop.is_array else [value])]
            return moved if prop.is_array else moved[0]

    shown, scale, period = {}, mask.noise_scale, mask.material_period_m
    for source in ("NOISE", "PROCEDURAL", "GENERATOR", "FILL", "BAKED"):
        mask.source = source
        first = drawn()
        for name, prop in fields.items():
            before = getattr(mask, name)
            before = before if type(before) in (bool, int, float, str) or not getattr(prop, "is_array", False) else list(before)
            value = other(prop, before)
            if value is None or name in mask_sources.EVERY | {"source"}:
                continue
            setattr(mask, name, value)
            if not np.array_equal(drawn(), first):
                shown.setdefault(source, set()).add(name)
            setattr(mask, name, before)
            mask.noise_scale, mask.material_period_m = scale, period   # units and periods write these
        assert np.array_equal(drawn(), first), source
        assert shown[source] <= mask_sources.READS[source], (source, shown[source] - mask_sources.READS[source])
    # The fields an assistant sets most do draw what their source says they do.
    assert {"procedural", "projection", "noise_scale", "scale", "rotation", "offset", "seed"} <= shown["PROCEDURAL"], shown
    assert shown["NOISE"] == {"noise_scale", "seed", "units"} and shown["BAKED"] == {"map_type"}, shown
    assert {"generator", "amount", "contrast", "noise_strength", "noise_scale"} <= shown["GENERATOR"], shown
    # The catalog says which level shows which share of a pattern, and which way its lines run.
    listed = ok("describe_fields", topic="catalogs")
    assert "a quarter" in listed["procedural_levels"] and listed["procedurals"]["DIRECTIONAL_SCRATCHES"].endswith("% v]"), listed["procedurals"]
    mask.source, mask.projection, mask.noise_scale = "PROCEDURAL", "UV", 8
    for kind in ("GRUNGE_FINE", "SAND_GRAIN", "BRUSHED_METAL_LINES"):
        half, quarter, tenth = map(float, listed["procedurals"][kind].split("[")[1].rstrip("] v").split())
        mask.procedural = kind
        for level, share in ((half, 0.5), (quarter, 0.25), (tenth, 0.1)):
            mask.black, mask.white = level, min(level + 1e-4, 1)
            covered = float((np.array(evaluate_masks(ts, layer, 128, 0, 128, {}, {})) > 0.5).mean())
            assert abs(covered - share) < 0.08, (kind, share, covered)
    ok("edit_stack", summary="Probe gone", operations=[{"op": "remove", "layer": "new:probe"}])
    bpy.data.images.remove(picture)

    base = {"op": "add_layer", "id": "new:base", "name": "Base", "channels": {"ROUGHNESS": 0.3}}

    def add(**values):
        return dict(summary="Pattern", operations=[base, {"op": "add_mask", "id": "new:cells", "name": "Cells", "layer": "new:base", "values": values}])

    refused("a NOISE mask does not read procedural, projection, scale. It is plain soft noise", "edit_stack",
            **add(source="NOISE", procedural="SCRATCHES", projection="TRIPLANAR", scale=[1, 4], noise_scale=9))
    refused("a PROCEDURAL mask does not read amount, contrast. black and white", "edit_stack",
            **add(source="PROCEDURAL", amount=0.4, contrast=3.0))
    refused("a GENERATOR mask does not read procedural", "edit_stack",
            **add(source="GENERATOR", generator="DIRT", procedural="FBM"))
    refused("a MESH mask does not read noise_scale. It reads mesh", "edit_stack",
            **add(source="MESH", mesh={"kind": "ATTRIBUTE", "attribute": "op_tag_body"}, noise_scale=9))
    assert "read_by_source" in ok("describe_fields", topic="mask")
    # Patterns are no assets, but whoever looks for one in the library finds it.
    found = ok("search_library", query="grunge")
    assert list(found["patterns"])[0].startswith("GRUNGE") and "PROCEDURAL" in found["patterns_use"], found
    assert found["patterns"]["GRUNGE_FINE"] == ok("describe_fields", topic="catalogs")["procedurals"]["GRUNGE_FINE"]
    assert "patterns" not in ok("search_library", query="grunge", kind="material")
    assert "patterns" not in ok("search_library", kind="effect")
    # Cells per scene unit say little: the answer gives their size on this model.
    texel, size = physical.texel_size(ts), lambda result: result["patterns"]["Base mask 1"]
    result = ok("edit_stack", **add(source="PROCEDURAL", procedural="FBM", projection="TRIPLANAR", noise_scale=5.0))
    assert size(result) == f"FBM cells 0.2 scene units wide, {0.2 / texel:.2g} texels", result
    change = {"op": "set", "layer": "new:base", "mask": "new:cells"}
    refused("this mask reads PROCEDURAL, and a mask keeps its source", "edit_stack", summary="x",
            operations=[dict(change, values={"source": "NOISE"})])
    refused("does not read contrast", "edit_stack", summary="x", operations=[dict(change, values={"contrast": 3.0})])
    assert "patterns" not in ok("edit_stack", summary="Shape", operations=[dict(change, values={"black": 0.2})])
    result = ok("edit_stack", summary="Tile", operations=[dict(change, values={"source": "PROCEDURAL", "projection": "UV"})])
    assert size(result) == f"FBM cells {texel * 512 / 5:.2g} scene units wide, {512 / 5:.2g} texels", result
    # A size on the model is drawn at that size, however small, and the answer says from which
    # resolution a texture can hold it.
    result = ok("edit_stack", summary="Grain", operations=[
        dict(change, values={"projection": "TRIPLANAR", "units": "PHYSICAL", "feature_size": texel})])
    assert size(result).endswith(
        f"1 texels: too fine to draw at this resolution, it reads from 1024 or with cells {2.1 * texel:.2g} scene units wide"), result
    cells = next(item for item in ts.layers if item.name == "Base").masks[0]
    assert abs(cells.noise_scale * texel - 1) < 1e-4, cells.noise_scale
    result = ok("edit_stack", summary="Dust", operations=[dict(change, values={"feature_size": 1e-5})])
    assert cells.noise_scale == PATTERN_CELLS and "at any resolution" in size(result), result
    # Scratches are far thinner than their cells and need more texels than grain does. The size
    # an answer advises is one that draws.
    sized = {"feature_size": 6 * texel}
    assert "too fine" not in size(ok("edit_stack", summary="Grain", operations=[dict(change, values=sized)]))
    result = ok("edit_stack", summary="Scratches", operations=[dict(change, values={"procedural": "SCRATCHES"})])
    assert "6 texels: too fine to draw at this resolution, it reads from 1024 or with cells " in size(result), result
    advised = float(size(result).split("with cells ")[1].split()[0])
    assert 12 * texel <= advised < 14 * texel, (advised / texel, result)
    result = ok("edit_stack", summary="Wider", operations=[dict(change, values={"feature_size": advised})])
    assert "too fine" not in size(result), result
    # With the model's real size known, sizes are real ones.
    real = dict(metres_per_unit=0.05, size_source="a ruler")
    assert ok("configure_texture_set", **real)["texture_set"]["real_size"]["metres_per_unit"] == 0.05
    result = ok("edit_stack", summary="Weave", operations=[
        dict(change, values={"feature_size": 0.2}),
        {"op": "set", "layer": "new:base", "channel": "ROUGHNESS", "values": {"procedural": "FBM", "projection": "TRIPLANAR", "procedural_scale": 0.25}}])
    assert size(result).startswith("SCRATCHES cells 10 mm wide") and result["patterns"]["Base ROUGHNESS"].startswith("FBM cells 0.2 m wide"), result
    # A surface sized in metres is told the same, and each of its channels can be resized.
    metre = texel * 0.05
    made = ok("author_material", summary="Oak", commands=[
        {"op": "create_surface", "id": "new:oak", "name": "Oak", "family": "WOOD",
         "values": {"color": [0.2, 0.1, 0.05, 1], "roughness_range": [0.4, 0.6], "period_m": 12 * metre, "height_m": 0.0001}}])
    told = made["patterns"]
    grained, pores = told["Oak finish BASE_COLOR"], told["Oak finish HEIGHT"]
    assert "too fine" not in grained and "(material_period_m), 12 texels" in grained, told
    assert pores.startswith("WOOD_PORES cells") and "3 texels: too fine to draw" in pores, told
    wider = [{"op": "set", "layer": "new:oak:finish", "channel": key, "values": {"material_period_m": 11 * metre}}
             for key in ("ROUGHNESS", "HEIGHT")]
    told = ok("edit_stack", summary="Pores", operations=wider)["patterns"]
    assert set(told) == {"Oak finish ROUGHNESS", "Oak finish HEIGHT"} and not any("too fine" in text for text in told.values()), told
    ok("edit_stack", summary="Oak gone", operations=[{"op": "remove", "layer": "new:oak"}])
    # Layers of the same name in different folders are told apart.
    worn = [dict(op="add_layer", id=f"new:{key}", name=name, kind="FOLDER") for key, name in (("a", "Slide"), ("b", "Frame"))]
    for key, cell in (("a", 0.2), ("a2", 0.3), ("b", 0.4)):
        worn += [dict(op="add_layer", id=f"new:worn_{key}", name="Worn", kind="FILL", parent=f"new:{key[0]}", channels={"ROUGHNESS": 0.4}),
                 dict(op="add_mask", id=f"new:worn_{key}_m", layer=f"new:worn_{key}", values=dict(
                     source="PROCEDURAL", procedural="FBM", projection="TRIPLANAR", units="PHYSICAL", feature_size=cell))]
    told = ok("edit_stack", summary="Same names", operations=worn)["patterns"]
    in_slide = sorted(item.id for item in ts.layers if item.name == "Worn" and item.masks[0].feature_size < 0.35)
    assert sorted(told) == sorted(["Frame > Worn mask 1", *(f"Worn ({key}) mask 1" for key in in_slide)]), told
    assert told["Frame > Worn mask 1"].startswith("FBM cells 20 mm wide"), told
    ok("edit_stack", summary="Base gone", operations=[
        {"op": "remove", "layer": layer} for layer in ("new:base", "new:a", "new:b")])


def grain(ts):
    """Grain that runs the way it is asked to: turned, or along one direction of the real part."""
    plank = board("Plank", (12, 14, 0.1))
    made = ok("create_texture_set", name="Plank", resolution="512", objects=[{"name": "Plank"}])
    ts = next(t for t in bpy.context.scene.open_painter.texture_sets if t.id == made["texture_set"]["id"])
    n = 512

    def halves(name):
        pixels = channel(ts, name)[..., :3].mean(axis=2)
        cells = ((0.05, 0.45, 0.05, 0.85), (0.575, 0.975, 0.55, 0.95))
        return [pixels[int(v0 * n) + 4:int(v1 * n) - 4, int(u0 * n) + 4:int(u1 * n) - 4]
                for u0, u1, v0, v1 in cells]

    # One part, laid out as two islands. A tag can take either of them.
    listed = ok("list_parts", islands=True)
    assert listed["columns"][:4] == ["object", "island", "part", "faces"], listed
    assert [row[:4] for row in listed["islands"]] == [["Plank", 0, 0, 1], ["Plank", 1, 0, 1]], listed
    assert listed["islands"][1][4:] == [12.05, 14, 0.2, 0.1, 0, 0.2] and listed["total"] == 2, listed
    assert ok("list_parts")["total"] == 1
    refused("islands 0 to 1, not 2", "tag_parts", tags=[
        {"name": "x", "rules": [{"object": "Plank", "islands": ["2"]}]}])
    refused("islands: use numbers", "tag_parts", tags=[
        {"name": "x", "rules": [{"object": "Plank", "islands": ["one"]}]}])
    ok("tag_parts", tags=[{"name": "right", "rules": [{"object": "Plank", "parts": ["0"], "islands": ["1"]}]}])
    assert [item.value for item in plank.data.attributes["op_tag_right"].data] == [False, True]

    # Library wood is drawn in the layout: turned counter-clockwise by what is asked, on every
    # island alike, so on a half that lies on its side the grain runs across the other's.
    def wood(turn=None):
        ok("edit_stack", summary="Wood", operations=[
            {"op": "add_asset", "id": "new:oak", "asset": "material:Oiled Dark Wood", "seed": 5,
             **({} if turn is None else {"turn": turn})}])
        found = [lines(half) for half in halves("BASE_COLOR")]
        ok("undo_change")
        return found

    plain, same, turned = wood(), wood(0), wood(30)
    assert off(*plain) < 12 and max(off(a, b) for a, b in zip(plain, same)) < 0.01, (plain, same)
    for before, after in zip(plain, turned):
        assert off(after, before + 30) < 8, (plain, turned)

    # Real sizes and directions need the model's own size, and the refusal says how to give it.
    def walnut(**values):
        return dict(summary="Walnut", commands=[
            {"op": "create_surface", "id": "new:walnut", "name": "Walnut", "family": "WOOD",
             "values": {"color": [0.12, 0.05, 0.02, 1], **values}}])

    along = dict(frame="WORLD", axis_u=[1, 0, 0], axis_v=[0, 0, 1])
    layers = len(ts.layers)
    refused("configure_texture_set {metres_per_unit, size_source}", "author_material", **walnut(**along))
    refused("configure_texture_set {metres_per_unit, size_source}", "author_material", **walnut(frame="COMPONENT", period_m=0.02))
    refused("together", "configure_texture_set", metres_per_unit=1)
    refused("together", "configure_texture_set", size_source="The artist")
    refused("how you know", "configure_texture_set", metres_per_unit=1, size_source="    ")
    assert "real_size" not in ok("configure_texture_set")["texture_set"] and len(ts.layers) == layers
    known = ok("configure_texture_set", metres_per_unit=1, size_source="The artist: the plank is 20 cm")
    assert known["texture_set"]["real_size"] == {
        "metres_per_unit": 1, "source": "The artist: the plank is 20 cm"}, known
    listed = next(t for t in ok("inspect_scene")["texture_sets"] if t["name"] == "Plank")
    assert listed["real_size"]["metres_per_unit"] == 1, listed
    # Along the plank on both halves, whichever way the layout turned them: up on the one that
    # stands, sideways on the one that lies on its side. And across it when that is asked. The
    # plank stands far from the scene's origin, which does not wash its rings out, and the
    # direction across follows when only the one along is given.
    for values, upright, on_its_side in (
        (dict(period_m=0.02, axis_v=[0, 0, 1]), 90, 0),
        (dict(period_m=0.02, frame="WORLD", axis_u=[0, 0, 1], axis_v=[1, 0, 0]), 0, 90),
    ):
        ok("author_material", **walnut(**values))
        stands, lies = (lines(half) for half in halves("BASE_COLOR"))
        assert off(stands, upright) < 12 and off(lies, on_its_side) < 12, (values, stands, lies)
        assert halves("BASE_COLOR")[0].std() > 0.004, (values, halves("BASE_COLOR")[0].std())
        ok("undo_change")
    refused("different directions", "author_material", **walnut(axis_u=[0, 0, 1], axis_v=[0, 0, 1]))
    refused("give each a length", "author_material", **walnut(axis_v=[0, 0, 0]))
    refused("use them with frame world", "author_material", **walnut(frame="COMPONENT", axis_v=[0, 0, 1]))
    assert len(ts.layers) == layers
    notes = " ".join(ok("describe_fields", topic="commands")["create_surface"])
    assert "axis_v runs along the grain" in notes and "metres_per_unit" in notes, notes


def boards(ts):
    """Wooden parts of one model are sawn from different places of the log."""
    # Three boards of one mesh, side by side, and a fourth that is an object of its own. In the
    # layout they stand next to one another, each 0.2 wide and 0.9 high.
    def planks(name, count, first):
        points, faces, uvs = [], [], []
        for index in range(count):
            x, u, base = 0.11 * index, 0.02 + 0.24 * (first + index), len(points)
            points += [(x, 0, 0), (x + 0.1, 0, 0), (x + 0.1, 0.45, 0), (x, 0.45, 0)]
            faces.append(tuple(range(base, base + 4)))
            uvs += [(u, 0.05), (u + 0.2, 0.05), (u + 0.2, 0.95), (u, 0.95)]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(points, [], faces)
        layer = mesh.uv_layers.new(name="UVMap")
        for loop, uv in enumerate(uvs):
            layer.data[loop].uv = uv
        obj = bpy.data.objects.new(name, mesh)
        obj.location = (16 + 0.11 * first, 14, 0.7)
        bpy.context.scene.collection.objects.link(obj)

    planks("Table", 3, 0)
    planks("Shelf", 1, 3)
    bpy.context.view_layer.update()
    made = ok("create_texture_set", name="Table", resolution="512", objects=[{"name": "Table"}, {"name": "Shelf"}])
    ts = next(t for t in bpy.context.scene.open_painter.texture_sets if t.id == made["texture_set"]["id"])
    ok("configure_texture_set", metres_per_unit=1, size_source="The artist: the table is 45 cm deep")

    def wood(**values):
        ok("author_material", summary="Boards", commands=[
            {"op": "create_surface", "id": "new:boards", "name": "Boards", "family": "WOOD",
             "values": {"color": [0.2, 0.09, 0.04, 1], "period_m": 0.012, **values}}])

    def grains():
        pixels, n = channel(ts, "BASE_COLOR")[..., :3].mean(axis=2), 512
        return [pixels[int(0.05 * n) + 4:int(0.95 * n) - 4, int((0.02 + 0.24 * i) * n) + 3:int((0.22 + 0.24 * i) * n) - 3]
                for i in range(4)]

    def alike(a, b):
        width = min(a.shape[1], b.shape[1])
        return float(np.corrcoef(a[:, :width].ravel(), b[:, :width].ravel())[0, 1])

    # Along the long side of every board, no board like another, and none mirrored on its middle.
    wood()
    seen = grains()
    for index, one in enumerate(seen):
        assert off(lines(one), 90) < 12 and one.std() > 0.004, (index, lines(one), one.std())
        assert abs(alike(one, one[:, ::-1])) < 0.4, (index, alike(one, one[:, ::-1]))
        for other in seen[index + 1:]:
            assert abs(alike(one, other)) < 0.4 and abs(alike(one, other[:, ::-1])) < 0.4, index
    # The same boards again, wherever the model stands.
    for name in ("Table", "Shelf"):
        bpy.data.objects[name].location.x += 3
    bpy.context.view_layer.update()
    assert min(alike(a, b) for a, b in zip(seen, grains())) > 0.98
    # Without the offset, as in files made before it, all show the one cut through the heart.
    fill = next(layer for layer in ts.layers if layer.type == "FILL")
    color = next(prop for prop in fill.channels if prop.channel == "BASE_COLOR")
    assert abs(color.material_member_offset - 30 * 0.012) < 1e-6, color.material_member_offset
    ok("edit_stack", summary="One cut", operations=[
        {"op": "set", "layer": fill.id, "channel": "BASE_COLOR", "values": {"material_member_offset": 0}}])
    seen = grains()
    assert min(alike(seen[0], other) for other in seen[1:]) > 0.7 and alike(seen[0], seen[0][:, ::-1]) > 0.6, (
        [alike(seen[0], other) for other in seen[1:]], alike(seen[0], seen[0][:, ::-1]))

    # A file may cut one board open along an edge of its faces, here into two halves that are
    # each wider than they are long. It is one piece of wood still, grown along the whole of it.
    mesh = bpy.data.meshes.new("Bench")
    mesh.from_pydata(
        [(x, y, 0) for low in (0, 0.15) for x, y in ((0, low), (0.2, low), (0.2, low + 0.15), (0, low + 0.15))],
        [], [(0, 1, 2, 3), (4, 5, 6, 7)])
    layer = mesh.uv_layers.new(name="UVMap")
    for loop in range(8):
        x, y, _ = mesh.vertices[loop].co
        layer.data[loop].uv = (0.05 + x / 0.375, 0.05 + 0.1 * (loop // 4) + y / 0.375)
    bench = bpy.data.objects.new("Bench", mesh)
    bench.location = (16, 16, 0.7)
    bpy.context.scene.collection.objects.link(bench)
    bpy.context.view_layer.update()
    made = ok("create_texture_set", name="Bench", resolution="512", objects=[{"name": "Bench"}])
    ts = next(t for t in bpy.context.scene.open_painter.texture_sets if t.id == made["texture_set"]["id"])
    ok("configure_texture_set", metres_per_unit=1, size_source="The artist: the bench is 30 cm deep")
    wood()
    pixels = channel(ts, "BASE_COLOR")[..., :3].mean(axis=2)
    near, far = (pixels[start + 4:start + 200, 30:294] for start in (26, 282))
    assert off(lines(near), 90) < 12 and off(lines(far), 90) < 12, (lines(near), lines(far))
    # Rows 2 mm from the cut on its two sides show one grain; the halves as a whole do not.
    seam = np.corrcoef(near[-2:].mean(axis=0), far[:2].mean(axis=0))[0, 1]
    assert seam > 0.7 and abs(alike(near, far)) < 0.4, (seam, alike(near, far))
    ok("configure_texture_set", texture_set="Table")


def stretching(ts):
    """A layout that does not follow the surface is named, and cut again on the meshes it is on."""
    crate = bpy.data.objects["Crate"]

    def keep_selection():
        for obj in bpy.context.view_layer.objects:
            obj.select_set(obj == crate)
        bpy.context.view_layer.objects.active = crate
        bpy.context.view_layer.update()

    def selection_kept(*objects):
        assert bpy.context.view_layer.objects.active == crate
        assert [obj.name for obj in bpy.context.view_layer.objects if obj.select_get()] == ["Crate"]
        assert all(obj.mode == "OBJECT" for obj in objects)

    # A kit of boxes that were cubes: every face fills the same cell of the UV square.
    board = box("Board", (0.4, 0.3, 0.02), (15, 0, 0.1))
    # This one is still a cube: the object is scaled, not the mesh.
    slab = box("Slab", (1, 1, 1), (15, 1, 0.1))
    slab.scale = (0.3, 0.2, 0.01)
    # Its shading is the artist's too: normals set by hand.
    slab.data.normals_split_custom_set_from_vertices([(0.0, 0.6, 0.8)] * 8)
    # One seam cannot open a box: the cut along it leaves the faces stretched.
    stiff = box("Stiff", (0.3, 0.1, 0.1), (15, 2, 0.1))
    stiff.data.edges[0].use_seam = True
    cut = box("Seamed", (0.3, 0.1, 0.1), (15, 3, 0.1), seams=True)
    # A cube laid out by hand, two of its faces joined along their edge: nothing is stretched.
    joined = box("Joined", (0.2, 0.2, 0.2), (15, 4, 0.1))
    bpy.context.view_layer.update()
    kit = (board, slab, stiff, cut, joined)
    for obj in kit:
        own_layout(obj, even=obj is joined)
    side, top = joined.data.polygons[2], joined.data.polygons[5]
    assert list(side.vertices) == [0, 4, 5, 1] and list(top.vertices) == [1, 5, 7, 3]
    uv = joined.data.uv_layers["UVMap"].data
    low, high = np.array(uv[side.loop_indices[0]].uv), np.array(uv[side.loop_indices[2]].uv)
    for loop, (u, v) in zip(top.loop_indices, ((0, 1), (1, 1), (1, 2), (0, 2))):
        uv[loop].uv = low + (high - low) * (u, v)

    def together():
        """The two joined faces still share the UVs of their common edge."""
        # Edit Mode rebuilt the mesh: its faces are read again.
        side, top = joined.data.polygons[2], joined.data.polygons[5]
        uv = joined.data.uv_layers.active.data
        return all(
            np.allclose(uv[side.loop_indices[a]].uv, uv[top.loop_indices[b]].uv, atol=1e-5)
            for a, b in ((3, 0), (2, 1))
        )

    assert together()
    keep_selection()
    before = {obj.name: stored(obj, "UVMap") for obj in kit}
    shapes = {obj.name: places(obj) for obj in kit}
    shading = corner_normals(slab)
    assert slab.data.has_custom_normals and np.allclose(shading.reshape(-1, 3), (0.0, 0.6, 0.8), atol=1e-4)

    made = ok("create_texture_set", name="Scaled kit", resolution="512", objects=[{"name": obj.name} for obj in kit])
    warnings = made["uv_warnings"]
    # The slab is 60 by 40 by 2 cm in the scene: its long edge gets 45 times more texture across.
    assert warnings[0].startswith("4 meshes have stretched UVs (Slab, Board, "), warnings
    assert "Joined" not in warnings[0] and "a face gets 45 times more texture one way" in warnings[0], warnings
    assert "configure_texture_set {unwrap: true} cuts and flattens them again" in warnings[0], warnings
    assert warnings[1].startswith("5 meshes overlap one another in UV space"), warnings
    assert warnings[1].endswith("The same call lays them out together."), warnings
    assert sum("stretched" in line for line in warnings) == 1 and "pack: true" not in str(warnings), warnings
    assert made["next"].startswith("configure_texture_set {unwrap: true} first"), made["next"]
    assert "uv_stretch" not in made and "uv_overlap" not in made, made
    kit_set = next(t for t in bpy.context.scene.open_painter.texture_sets if t.name == "Scaled kit")

    # A mesh that cannot enter Edit Mode stops it. Nothing of it stays, and the scaled object's
    # mesh has its own coordinates.
    slab.hide_select = True
    refused("could not be laid out", "configure_texture_set", unwrap=True)
    slab.hide_select = False
    assert all(uv_maps(obj) == [("UVMap", True)] for obj in kit), [uv_maps(obj) for obj in kit]
    assert all(np.array_equal(stored(obj, "UVMap"), before[obj.name]) for obj in kit)
    assert all(np.array_equal(places(obj), shapes[obj.name]) for obj in kit)

    done = ok("configure_texture_set", unwrap=True)
    assert done["status"] == "Unwrapped" and done["uv_map"] == "Open Painter" and done["meshes"] == 5, done
    assert done["unwrapped"] == {
        "Slab": "face angle", "Board": "face angle", "Seamed": "seams",
        "Stiff": "face angle: its seams left it stretched",
    }, done["unwrapped"]
    assert "had stretched UVs and were cut and flattened again" in done["note"], done["note"]
    assert "Their own UV maps are still in the file" in done["note"], done["note"]
    # What is left is the bake's note on the scaled object: no stretch, no overlap.
    assert done["uv_warnings"] == ["Slab: Non-uniform scale: cage distance uses world units"], done["uv_warnings"]
    assert "uv_stretch" not in done and "uv_overlap" not in done, done
    for obj in kit:
        assert uv_maps(obj) == [("UVMap", False), ("Open Painter", True)], uv_maps(obj)
        assert obj.data.uv_layers.active.name == "Open Painter"
        assert np.array_equal(stored(obj, "UVMap"), before[obj.name]), obj.name
        # The mesh is as the artist made it, and so is the object.
        assert np.array_equal(places(obj), shapes[obj.name]), obj.name
    assert np.allclose(slab.scale, (0.3, 0.2, 0.01))
    assert slab.data.has_custom_normals and np.allclose(corner_normals(slab), shading, atol=1e-5)
    selection_kept(*kit)
    # One layout that follows the surface the scene shows: the scaled object's too.
    one_layout(kit, 30)
    # The mesh that was not stretched kept its islands.
    assert together()
    assert [f.message for f in doctor_uvs(kit_set)] == ["Non-uniform scale: cage distance uses world units"]
    refused("nothing to cut again", "configure_texture_set", unwrap=True)
    refused("already share one layout", "configure_texture_set", pack=True)

    # Packed first, the stretch is still there and the answer says so. The meshes are then cut
    # again in the UV map they got, not in another.
    pair = [box("Lid", (0.4, 0.3, 0.05), (16, 0, 0.1)), box("Tray", (0.4, 0.3, 0.05), (16, 1, 0.1)),
            box("Base", (0.4, 0.3, 0.05), (16, 2, 0.1), seams=True)]
    bpy.context.view_layer.update()
    for obj in pair:
        own_layout(obj, even=False)
    keep_selection()
    ok("create_texture_set", name="Twice", resolution="512", objects=[{"name": obj.name} for obj in pair])
    packed = ok("configure_texture_set", pack=True)
    assert packed["status"] == "Packed" and "unwrapped" not in packed, packed
    assert packed["uv_warnings"][0].startswith("3 meshes have stretched UVs (") and len(packed["uv_warnings"]) == 1, packed
    assert "configure_texture_set {unwrap: true}" in packed["uv_warnings"][0], packed
    was = {obj.name: stored(obj, "Open Painter") for obj in pair}
    # The base is cut along its seams first. The tray then stops the call, and the base has
    # the layout of the pack again.
    pair[1].hide_select = True
    refused("could not be laid out", "configure_texture_set", unwrap=True)
    pair[1].hide_select = False
    assert all(uv_maps(obj) == [("UVMap", False), ("Open Painter", True)] for obj in pair)
    assert all(np.array_equal(stored(obj, "Open Painter"), was[obj.name]) for obj in pair)
    ok("bake_maps", maps=["WORLD_NORMAL"])
    again = ok("configure_texture_set", unwrap=True)
    assert again["status"] == "Unwrapped", again
    assert again["unwrapped"] == {"Lid": "face angle", "Tray": "face angle", "Base": "seams"}, again
    assert again["bake_again"] == ["WORLD_NORMAL"] and "bake each one again" in again["note"], again
    assert "uv_warnings" not in again, again
    assert all(uv_maps(obj) == [("UVMap", False), ("Open Painter", True)] for obj in pair)
    one_layout(pair, 18)
    selection_kept(*pair)

    # Meshes without UVs: the first layout follows the scene's sizes too.
    bare = box("Bare slab", (1, 1, 1), (17, 0, 0.1)), box("Bare block", (0.2, 0.2, 0.2), (17, 1, 0.1))
    bare[0].scale = (0.4, 0.2, 0.02)
    bpy.context.view_layer.update()
    shape = places(bare[0])
    keep_selection()
    made = ok("create_texture_set", name="Bare kit", resolution="512", unwrap=True,
              objects=[{"name": obj.name} for obj in bare])
    assert made["unwrapped"] == {"Bare slab": "face angle", "Bare block": "face angle"}, made
    # No stretch and no overlap: only the bake's note on the scaled object.
    assert made["uv_warnings"] == ["Bare slab: Non-uniform scale: cage distance uses world units"], made
    assert made["next"].startswith("list_parts"), made
    assert np.array_equal(places(bare[0]), shape)
    one_layout(bare, 12)
    selection_kept(*bare)

    # A mesh with shape keys holds its shape in them and is laid out as it is. Stretched by its
    # object's scale, it is named, and the answer does not send the assistant round again.
    keyed = box("Keyed", (0.2, 0.2, 0.2), (18, 0, 0.1))
    keyed.shape_key_add(name="Basis")
    keyed.shape_key_add(name="Bent").data[0].co = (-0.3, -0.3, -0.3)
    keyed.scale = (4, 1, 1)
    bpy.context.view_layer.update()
    shape, keys = places(keyed), [tuple(point.co) for block in keyed.data.shape_keys.key_blocks for point in block.data]
    keep_selection()
    made = ok("create_texture_set", name="Keyed", resolution="512", unwrap=True, objects=[{"name": "Keyed"}])
    assert made["uv_warnings"][0].startswith("1 mesh has stretched UVs (Keyed): a face gets "), made
    assert made["uv_warnings"][0].endswith("It could not be laid out better here: tell the artist."), made
    assert "configure_texture_set" not in str(made["uv_warnings"]) and made["next"].startswith("list_parts"), made
    assert np.array_equal(places(keyed), shape)
    assert keys == [tuple(point.co) for block in keyed.data.shape_keys.key_blocks for point in block.data]
    # Asked to cut it again, the add-on does, and says that the stretch is still there.
    left = ok("configure_texture_set", unwrap=True)
    assert left["status"] == "Unwrapped" and left["unwrapped"] == {"Keyed": "face angle"}, left
    assert left["uv_warnings"][0].startswith("1 mesh has stretched UVs (Keyed)"), left
    assert left["uv_warnings"][0].endswith("It could not be laid out better here: tell the artist."), left
    assert "configure_texture_set" not in str(left["uv_warnings"]), left
    assert uv_maps(keyed) == [("UVMap", False), ("Open Painter", True)], uv_maps(keyed)
    assert np.array_equal(places(keyed), shape)


def doctor_uvs(ts):
    from open_painter.baking import doctor

    return [finding for finding in doctor.check_uvs(ts) if finding.severity == "WARNING"]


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
    refused("no object or collection named", "render_view", hide=["Ghost"])
    # Height and slope as describe_fields explains them: invert comes after the levels.
    said = ok("describe_fields", topic="catalogs")["generators_use"]
    assert "black 0, white 0.2, invert true" in said["POSITION"] and "black 0.6, white 0.95" in said["WORLD_NORMAL"]
    plain = channel(ts, "BASE_COLOR").copy()
    front, top = [(0.125, 0.01 + 0.23 * share) for share in (0.02, 0.1, 0.3, 0.9)], (0.125, 0.375)
    for name, values in (("POSITION", {"white": 0.2, "invert": True}), ("WORLD_NORMAL", {"black": 0.6, "white": 0.95})):
        ok("edit_stack", summary=name, operations=[
            {"op": "add_layer", "id": "new:where", "name": "Where", "channels": {"BASE_COLOR": "#ff0000"}},
            {"op": "add_mask", "id": "new:where_mask", "layer": "new:where", "values": {
                "source": "GENERATOR", "generator": name, "amount": 0.5, "contrast": 1, "noise_strength": 0, **values}}])
        color = channel(ts, "BASE_COLOR")
        covered = [1 - at(color, *place)[1] / at(plain, *place)[1] for place in (*front, top)]
        expected = [0.9, 0.5, 0, 0, 0] if name == "POSITION" else [0, 0, 0, 0, 1]
        assert np.allclose(covered, expected, atol=0.03), (name, covered)
        ok("undo_change")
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
            crate = ts.id
            for step in (bake, stack, evaluators, decal, redrawn, paint, returning, library, smart, output, respect,
                         bare, sized, unwrapping, packing, imported, patterns, grain, boards, stretching):
                # Steps before this one made sets of their own: the crate is the target again, and
                # it is looked up anew, since a new set can move the others in memory.
                ok("configure_texture_set", texture_set=crate)
                step(next(item for item in bpy.context.scene.open_painter.texture_sets if item.id == crate))
                print("MCP_STEP", step.__name__, flush=True)
            ok("configure_texture_set", texture_set=crate)
            shared(crate)
            other = sets.create(bpy.context.scene, "Artist set", 512)
            refused("this session may edit its own", "configure_texture_set", texture_set=other.id)
        finally:
            bridge.disconnect()
    print("MCP_MESH_TOOLS_PASS", flush=True)


if __name__ == "__main__":
    # A blocked render would otherwise only show as a timeout, without saying where.
    faulthandler.dump_traceback_later(1200, exit=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
