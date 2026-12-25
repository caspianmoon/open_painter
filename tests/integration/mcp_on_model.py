"""The assistant's picture of a map, a bake, a mask or a tag on the model itself.

A flat UV picture says what a mask holds; only the model says where it lands. Two boxes side by
side belong to the texture set and a third above them does not; a fourth below them gives the
set one of its two material slots. Seen from the front, the tagged box must be white and the
other one dark but visible, nothing outside the set may be drawn, faces in the slot the set does
not texture must not hide the set's own, and the artist's scene must be left as it was: the
picture is made from copies in a scene of its own.
"""

import faulthandler
import sys
import tempfile
import traceback
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import open_painter
from open_painter.studio import bridge, output_tools, workshop
from open_painter.studio import session as sessions

HALF = 0.025  # half a box's side, in metres
PLACES = {
    "Left": (-0.06, 0, 0),
    "Right": (0.06, 0, 0),
    "Other": (0, 0, 0.08),
    "Half": (0, 0, -0.08),
}
# Three faces in a row in front of the boxes: the first in UDIM tile 1001, the other two in 1002.
TILES = {
    "Tile 1001": (-0.03, -0.2, 0),
    "Near half of 1002": (0, -0.2, 0),
    "Far half of 1002": (0.03, -0.2, 0),
}
PLACES.update(TILES)
EYE, LENS, SIDE, SENSOR = (0.0, -0.6, 0.0), 50.0, 320, 36.0
CAMERA = dict(location=list(EYE), target=[0, 0, 0], lens=LENS, width=SIDE, height=SIDE)
BACKDROP = output_tools.MapStage.BACKDROP
# Close on the edge that the Left box's front and right faces share: a UV seam, seen at 45
# degrees from both sides, down the middle of the picture.
EDGE = (PLACES["Left"][0] + HALF, -HALF, 0.0)
SEAM = dict(
    location=[EDGE[0] + 0.1, EDGE[1] - 0.1, 0.0],
    target=list(EDGE),
    lens=120.0,
    width=SIDE,
    height=SIDE,
)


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


def fixture():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    for name, place in PLACES.items():
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=2 * HALF)
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        bm.free()
        if name == "Half":
            # Its front and back faces are in a second slot, which the set does not texture.
            for label in ("Half body", "Half panes"):
                mesh.materials.append(bpy.data.materials.new(label))
            for polygon in mesh.polygons:
                polygon.material_index = int(abs(polygon.normal.y) > 0.9)
        obj = bpy.data.objects.new(name, mesh)
        obj.location = place
        bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = bpy.data.objects["Left"]
    bpy.context.view_layer.update()


def state():
    """Everything a picture must leave alone: the file's datablocks and the artist's objects."""
    kinds = (
        "scenes",
        "objects",
        "meshes",
        "materials",
        "images",
        "worlds",
        "cameras",
        "lights",
        "collections",
        "node_groups",
        "textures",
    )
    blocks = {
        kind: frozenset(block.as_pointer() for block in getattr(bpy.data, kind)) for kind in kinds
    }
    objects = tuple(
        (
            obj.name,
            obj.data.as_pointer(),
            obj.hide_render,
            obj.hide_viewport,
            obj.hide_get(),
            obj.select_get(),
            tuple(
                (slot.link, slot.material.as_pointer() if slot.material else 0)
                for slot in obj.material_slots
            ),
        )
        for obj in bpy.context.scene.objects
    )
    view = bpy.context.view_layer
    return (
        blocks,
        objects,
        bpy.context.scene.as_pointer(),
        view.objects.active.name if view.objects.active else "",
    )


def changes(before):
    """What differs from an earlier ``state``, by name."""
    after, found = state(), []
    for kind, blocks in after[0].items():
        if blocks != before[0][kind]:
            names = sorted(
                b.name for b in getattr(bpy.data, kind) if b.as_pointer() not in before[0][kind]
            )
            found.append((kind, len(blocks) - len(before[0][kind]), names[:6]))
    if after[1:] != before[1:]:
        found.append("objects, scene or active object")
    return found


def shot(**args):
    """One picture; the file and the scene are as they were."""
    before = state()
    result = ok("render_view", **args)
    assert not changes(before), ("the picture changed the artist's file", changes(before), args)
    return result


def refused(text, **args):
    before = state()
    result = call("render_view", **args)
    assert text.lower() in result.get("error", "").lower(), (args, result)
    assert not changes(before), ("a refused picture left something behind", changes(before), args)


def picture(result):
    """The saved picture's colours, bottom row first."""
    path = output_tools.ROOT / result["file"].removeprefix("~/OpenPainter/")
    image = bpy.data.images.load(str(path))
    try:
        width, height = image.size
        assert (width, height) == (SIDE, SIDE), (width, height)
        pixels = np.empty(width * height * 4, np.float32)
        image.pixels.foreach_get(pixels)
    finally:
        bpy.data.images.remove(image)
    return pixels.reshape(height, width, 4)[..., :3]


def seen(colours, name, reach=6, face=(0, -HALF, 0), eye=EYE, target=(0, 0, 0)):
    """The mean colour around the middle of one face of a box (its front one), as the camera sees it."""
    place, aim = Vector(eye), Vector(target)
    turn = (aim - place).to_track_quat("-Z", "Y")
    right, up, back = (turn @ Vector(axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
    point = Vector(PLACES[name]) + Vector(face) - place
    depth = -point.dot(back)
    x = int(round((0.5 + point.dot(right) / depth * LENS / SENSOR) * SIDE - 0.5))
    y = int(round((0.5 + point.dot(up) / depth * LENS / SENSOR) * SIDE - 0.5))
    return colours[y - reach : y + reach + 1, x - reach : x + reach + 1].reshape(-1, 3).mean(axis=0)


def seam(colours):
    """How far the picture's middle columns, where the seam runs, stray from the faces beside it."""
    middle = SIDE // 2
    row = colours[middle - 2 : middle + 3].mean(axis=0)
    beside = np.concatenate([row[middle - 14 : middle - 7], row[middle + 7 : middle + 14]])
    assert np.ptp(beside, axis=0).max() < 0.04, ("the two faces are one flat colour", beside)
    return float(np.abs(row[middle - 4 : middle + 4] - beside.mean(axis=0)).max())


def backdrop(colour):
    return colour[2] > colour[0] + 0.1 and np.abs(colour - np.asarray(BACKDROP)).max() < 0.06


def tags():
    ok("tag_parts", tags=[{"name": "left", "rules": [{"object": "Left"}]}])
    # Flat: the tag in UV space, with statistics.
    flat = ok("render_view", tag="left", width=512)
    assert flat["tag"] == "left" and "on_model" not in flat and "tag-left" in flat["file"], flat
    stats = flat["statistics"]
    assert (
        stats["maximum"][0] == 1.0 and stats["minimum"][0] == 0.0 and 0.05 < stats["mean"][0] < 0.95
    ), stats
    # On the model: white on the tagged box; the other box is dark but drawn, so its shape reads.
    result = shot(tag="left", on_model=True, **CAMERA)
    assert result["on_model"] is True and result["tag"] == "left" and "statistics" not in result, (
        result
    )
    assert "-left-on-model-" in result["file"] and "Lightened" in result["note"], result
    colours = picture(result)
    left, right = seen(colours, "Left"), seen(colours, "Right")
    assert left.min() > 0.85, left
    lift = output_tools.LIFT
    assert np.abs(right - lift).max() < 0.05, (right, lift)
    # The backdrop is the plain blue, and an object outside the set is not in the picture at all.
    corner = colours[4:16, 4:16].reshape(-1, 3).mean(axis=0)
    assert backdrop(corner), corner
    assert backdrop(seen(colours, "Other")), seen(colours, "Other")
    # Faces of the set's mesh in slots the set does not texture are dark glass. The box's front
    # and back are such faces: straight on, the backdrop shows through both as through one.
    veil, elsewhere = output_tools.MapStage.VEIL, np.asarray(output_tools.MapStage.ELSEWHERE)
    through = veil * elsewhere + (1 - veil) * np.asarray(BACKDROP)
    assert np.abs(seen(colours, "Half") - through).max() < 0.03, (seen(colours, "Half"), through)
    assert "dark glass" in result["note"], result
    # So what the set textures behind such a face can be checked, as fittings are through the
    # glass tube around them: from the side, the box's tagged wall shows through its front.
    ok("tag_parts", tags=[{"name": "half", "rules": [{"object": "Half"}]}])
    eye = (0.35, -0.6, -0.08)
    aside = picture(
        shot(
            tag="half",
            on_model=True,
            location=list(eye),
            target=list(PLACES["Half"]),
            lens=LENS,
            width=SIDE,
            height=SIDE,
        )
    )
    wall = seen(aside, "Half", reach=2, eye=eye, target=PLACES["Half"])
    assert 0.3 < wall.min() and wall.max() < 0.6, wall
    # A hidden mesh of the set is left out; its place shows the backdrop.
    hidden = picture(shot(tag="left", on_model=True, hide=["Right"], **CAMERA))
    assert seen(hidden, "Left").min() > 0.85 and backdrop(seen(hidden, "Right")), seen(
        hidden, "Right"
    )
    # An object the artist hid from renders still shows: the picture is of the set, not of the scene.
    bpy.data.objects["Left"].hide_render = True
    try:
        assert seen(picture(shot(tag="left", on_model=True, **CAMERA)), "Left").min() > 0.85
    finally:
        bpy.data.objects["Left"].hide_render = False
    # The shape reads: a face turned away from the camera is darker than one that faces it.
    eye = (0.6, -0.2, 0.0)
    oblique = picture(
        shot(
            tag="left",
            on_model=True,
            hide=["Right"],
            location=list(eye),
            target=list(PLACES["Left"]),
            lens=LENS,
            width=SIDE,
            height=SIDE,
        )
    )
    front = seen(oblique, "Left", reach=2, eye=eye, target=PLACES["Left"])
    side = seen(oblique, "Left", reach=2, face=(HALF, 0, 0), eye=eye, target=PLACES["Left"])
    assert side.min() > 0.9 and 0.45 < front.max() < side.min() - 0.2, (front, side)
    # No line along a UV seam: the tag is on both sides of it, and so is the picture.
    assert seam(picture(shot(tag="left", on_model=True, **SEAM))) < 0.05, (
        "a tag shows a line along a UV seam"
    )
    # A named view frames the set by itself.
    framed = picture(shot(tag="left", on_model=True, view="FRONT", width=SIDE, height=SIDE))
    half = framed[:, : SIDE // 2].reshape(-1, 3), framed[:, SIDE // 2 :].reshape(-1, 3)
    assert (half[0].min(axis=1) > 0.85).mean() > 0.02 and (
        half[1].min(axis=1) > 0.85
    ).mean() == 0.0, "FRONT shows the tagged box on the left only"


def masks_and_maps():
    ok(
        "edit_stack",
        summary="Red on the tagged box",
        operations=[
            {
                "op": "add_layer",
                "id": "new:red",
                "name": "Red",
                "channels": {"BASE_COLOR": "#c81e1e", "ROUGHNESS": 0.4},
            },
            {
                "op": "add_mask",
                "id": "new:red_mask",
                "layer": "new:red",
                "values": {
                    "source": "MESH",
                    "mesh": {"kind": "ATTRIBUTE", "attribute": "op_tag_left"},
                },
            },
        ],
    )
    layer = "new:red"
    # A plain render first: it makes the engine's own cached sources for the new layer, once.
    ok("render_view", **CAMERA)
    flat = ok("render_view", mask_layer=layer, width=512)
    assert (
        flat["statistics"]["maximum"][0] == 1.0 and 0.05 < flat["statistics"]["mean"][0] < 0.95
    ), flat
    # Where a layer applies: its mask, white on the box it covers.
    masked = shot(mask_layer=layer, on_model=True, **CAMERA)
    assert masked["mask_layer"] == layer and "-mask-on-model-" in masked["file"], masked
    colours = picture(masked)
    assert seen(colours, "Left").min() > 0.85 and seen(colours, "Right").max() < 0.25, (
        seen(colours, "Left"),
        seen(colours, "Right"),
    )
    # A colour channel keeps its colours: no lift, and the display transform of a colour.
    colour = shot(map="BASE_COLOR", on_model=True, **CAMERA)
    assert "Lightened" not in colour["note"], colour
    colours = picture(colour)
    left, right = seen(colours, "Left"), seen(colours, "Right")
    assert left[0] > left[1] + 0.3 and left[0] > left[2] + 0.3, left
    assert np.abs(right - right.mean()).max() < 0.05, right
    assert np.abs(left - np.asarray([200, 30, 30]) / 255).max() < 0.08, left
    assert backdrop(colours[4:16, 4:16].reshape(-1, 3).mean(axis=0))
    # Neither view shows a line along a UV seam of the box the layer covers. The CPU evaluator
    # leaves the gaps between UV islands as the stack computes them, without the layer: a
    # finished channel is carried into them for the picture, as the live engine's maps are.
    before = ok("configure_texture_set")["texture_set"]["evaluation"]
    for backend in ("LIVE", "CPU"):
        assert (
            ok("configure_texture_set", evaluation=backend)["texture_set"]["evaluation"] == backend
        )
        for view in (dict(mask_layer=layer), dict(map="BASE_COLOR"), dict(map="ROUGHNESS")):
            strayed = seam(picture(shot(on_model=True, **view, **SEAM)))
            assert strayed < 0.05, ("a line along a UV seam", backend, view, strayed)
    ok("configure_texture_set", evaluation=before)
    # A value channel is written as it is, lifted off black: roughness 0.4 on the red box.
    rough = picture(shot(map="ROUGHNESS", on_model=True, **CAMERA))
    lift = output_tools.LIFT
    assert np.abs(seen(rough, "Left") - (0.4 * (1 - lift) + lift)).max() < 0.05, seen(rough, "Left")


def bakes():
    ok("bake_maps", maps=["WORLD_NORMAL"])
    baked = shot(baked="WORLD_NORMAL", on_model=True, **CAMERA)
    assert baked["baked"] == "WORLD_NORMAL" and "Lightened" not in baked["note"], baked
    colours = picture(baked)
    # Both front faces look down -Y: (0.5, 0, 0.5) as a stored normal, neither lifted nor toned.
    for name in ("Left", "Right"):
        assert np.abs(seen(colours, name) - np.asarray([0.5, 0.0, 0.5])).max() < 0.06, (
            name,
            seen(colours, name),
        )


def tiles():
    """A set of one UDIM tile: the map is read through the UV map the set was made from."""
    from open_painter.core import udim

    xs, low, high, y = (-0.045, -0.015, 0.015, 0.045), -0.015, 0.015, -0.2
    mesh = bpy.data.meshes.new("Tiles")
    mesh.from_pydata(
        [(x, y, z) for x in xs for z in (low, high)],
        [],
        [(2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1) for i in range(3)],
    )
    layer = mesh.uv_layers.new(name="UVMap")
    spans = ((0.0, 1.0), (1.0, 1.5), (1.5, 2.0))
    for polygon in mesh.polygons:
        left, right = spans[polygon.index]
        for loop, uv in zip(polygon.loop_indices, ((left, 0), (right, 0), (right, 1), (left, 1))):
            layer.data[loop].uv = uv
    obj = bpy.data.objects.new("Tiles", mesh)
    bpy.context.scene.collection.objects.link(obj)
    for other in bpy.context.scene.objects:
        other.select_set(other is obj)
    bpy.context.view_layer.objects.active = obj
    members = udim.create(bpy.context.scene, [obj], "Tiles", 512)
    # The artist renders with another UV map by now: the tile's set still reads the one it was made from.
    mesh.uv_layers.new(name="Lightmap", do_init=False).active_render = True
    bridge.session.own(next(ts for ts in members if ts.udim_tile == 1002))
    ok(
        "tag_parts",
        tags=[
            {
                "name": "near",
                "rules": [
                    {
                        "object": "Tiles",
                        "bounds_min": [-0.016, -0.3, -0.1],
                        "bounds_max": [0.016, -0.1, 0.1],
                    }
                ],
            }
        ],
    )
    colours = picture(shot(tag="near", on_model=True, **CAMERA))
    spot = {name: seen(colours, name, face=(0, 0, 0)) for name in TILES}
    assert spot["Near half of 1002"].min() > 0.85, spot
    assert np.abs(spot["Far half of 1002"] - output_tools.LIFT).max() < 0.05, spot
    # The other tile's faces belong to another set: dark glass, here with the backdrop behind it.
    veil, elsewhere = output_tools.MapStage.VEIL, np.asarray(output_tools.MapStage.ELSEWHERE)
    through = veil * elsewhere + (1 - veil) * np.asarray(BACKDROP)
    assert np.abs(spot["Tile 1001"] - through).max() < 0.03, (spot, through)


def refusals():
    refused("name one", on_model=True, **CAMERA)
    refused("tagged nope", tag="nope", on_model=True, **CAMERA)
    refused("tagged nope", tag="nope")
    refused("every mesh", tag="left", on_model=True, hide=["Left", "Right", "Half"], **CAMERA)
    refused("no object or collection named", tag="left", on_model=True, hide=["Ghost"], **CAMERA)
    # A camera that cannot be placed is refused after the stage scene exists: nothing of it stays.
    refused(
        "same point",
        tag="left",
        on_model=True,
        location=[0, 0, 0],
        target=[0, 0, 0],
        width=SIDE,
        height=SIDE,
    )
    refused("one of", tag="left", map="BASE_COLOR", on_model=True, **CAMERA)


def main():
    open_painter.register()
    fixture()
    with tempfile.TemporaryDirectory() as folder:
        output_tools.ROOT = workshop.OUTPUT = Path(folder)
        bridge.connection = Line()
        bridge.session = sessions.Session(bpy.context, ())
        bridge.expires = bridge.ends = float("inf")
        bridge.session.grants = {"SET", "SCENE", "VIEWS"}
        try:
            # Before a set exists, every picture of one names the tool that makes it.
            refused("use create_texture_set", tag="left", on_model=True, **CAMERA)
            refused("use create_texture_set", map="BASE_COLOR")
            assert "Use create_texture_set" in call("export_textures", preset="UNREAL")["error"]
            ok(
                "create_texture_set",
                name="Pair",
                resolution="512",
                objects=[{"name": "Left"}, {"name": "Right"}, {"name": "Half", "slot": 0}],
                unwrap=True,
            )
            tags()
            masks_and_maps()
            bakes()
            refusals()
            tiles()
        finally:
            bridge.disconnect()
    print("MCP_ON_MODEL_PASS", flush=True)


if __name__ == "__main__":
    faulthandler.dump_traceback_later(1200, exit=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
