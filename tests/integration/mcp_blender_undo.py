"""A relayed edit is one Blender undo step, as the Assistant panel says. No network.

Dispatched as the bridge does: Ctrl+Z takes back the assistant's last change and nothing
before it, and a refused request leaves no step behind.
"""

import sys
import traceback
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import open_painter
from open_painter.core import image_manager
from open_painter.studio import bridge
from open_painter.studio import session as sessions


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


def layers():
    """The stack as Blender holds it now: an undo replaces every reference to it."""
    return sorted(layer.name for layer in bpy.context.scene.open_painter.texture_sets[0].layers)


def add(name, value):
    alias = "new:" + name.lower()
    channels = {"ROUGHNESS": value}
    ok(
        "edit_stack",
        summary=name,
        operations=[{"op": "add_layer", "id": alias, "name": name, "channels": channels}],
    )


def lettering():
    """Undo and redo restore a resolution without telling anyone: decals still follow it."""

    def picture():
        layer = bpy.context.scene.open_painter.texture_sets[0].layers[0]
        image = next(prop.image for prop in layer.channels if prop.image)
        return tuple(image.size), image_manager.pixels(image)

    ok(
        "edit_stack",
        summary="Label",
        operations=[
            {
                "op": "add_decal",
                "id": "new:label",
                "name": "Label",
                "frame": {
                    "origin": [0, -1, 0],
                    "axis_u": [1, 0, 0],
                    "axis_v": [0, 0, 1],
                    "extent": [1.6, 0.8],
                },
                "art": [{"text": "LOT 7", "size": 0.6, "color": "#ff8000"}],
            }
        ],
    )
    small = picture()
    ok("configure_texture_set", resolution="1024")
    large = picture()
    assert abs(large[0][0] - 2 * small[0][0]) <= 1, (small[0], large[0])
    for step, resolution, (size, pixels) in (
        (bpy.ops.ed.undo, "512", small),
        (bpy.ops.ed.redo, "1024", large),
        (bpy.ops.ed.undo, "512", small),
    ):
        assert step() == {"FINISHED"}
        assert bpy.context.scene.open_painter.texture_sets[0].resolution == resolution
        now = picture()
        assert now[0] == size and np.array_equal(now[1], pixels), (resolution, now[0], size)


def ownership():
    """Undo puts an earlier state of the assistant's painting back, which makes nothing the artist's."""
    stroke = {"points": [[-0.5, -1, 0.2], [0.5, -1, 0.2]], "radius": 0.1}

    def opacity(value, layer="new:grime"):
        operations = [{"op": "set", "layer": layer, "values": {"opacity": value}}]
        return call("edit_stack", summary="Fade", operations=operations)

    ok("paint_strokes", id="new:grime", name="Grime", strokes=[stroke])
    ok("paint_strokes", id="new:grime", strokes=[dict(stroke, radius=0.2)])
    back, again = bpy.ops.ed.undo, bpy.ops.ed.redo
    for steps, count in (((back, again), 2), ((back,), 1)):
        for step in steps:
            assert step() == {"FINISHED"}
        assert len(bpy.context.scene.open_painter.strokes) == count, count
        assert "error" not in opacity(0.5 + 0.1 * count), count
        assert back() == {"FINISHED"}
    # Neither does an undo of what the assistant changed on a path of its own.
    seam = {"points": [[-0.5, -1, 0.5], [0.5, -1, 0.5]], "radius": 0.04, "pattern": "DASHES"}
    path = ok("paint_paths", id="new:seam", name="Seam", paths=[seam])["stroke_ids"][0]
    ok("edit_path", stroke=path, changes={"pitch": 6})
    assert back() == {"FINISHED"}
    assert "error" not in opacity(0.7, "new:seam")
    for _ in range(2):  # the opacity and the path
        assert back() == {"FINISHED"}
    # The artist's own change to a stroke does, and taking it back in time does not.
    for undone in (True, False):
        bpy.context.scene.open_painter.strokes[0].radius = 0.3
        bpy.ops.ed.undo_push(message="Wider")
        if undone:
            assert bpy.ops.ed.undo() == {"FINISHED"}
            assert abs(bpy.context.scene.open_painter.strokes[0].radius - 0.1) < 1e-6
        assert ("error" in opacity(0.9)) != undone, undone


def main():
    open_painter.register()
    scene = bpy.context.scene
    bridge.connection = Line()
    bridge.session = sessions.Session(bpy.context, ())
    bridge.expires = bridge.ends = float("inf")
    bridge.session.grants = {"SET", "SCENE"}
    try:
        ok("create_texture_set", name="Cube", resolution="512", objects=[{"name": "Cube"}])
        # The artist's own step before the assistant's, told apart by a marker of its own.
        scene.frame_current = 7
        bpy.ops.ed.undo_push(message="Artist step")
        add("Coat", 0.3)
        add("Second", 0.6)
        assert layers() == ["Coat", "Second"], layers()

        assert bpy.ops.ed.undo() == {"FINISHED"}
        assert layers() == ["Coat"] and bpy.context.scene.frame_current == 7, layers()
        assert [item["name"] for item in ok("get_material")["layers"]] == ["Coat"]
        assert bpy.ops.ed.undo() == {"FINISHED"}
        assert layers() == [] and bpy.context.scene.frame_current == 7, layers()
        assert bpy.ops.ed.redo() == {"FINISHED"}
        assert layers() == ["Coat"], layers()

        # A refused request leaves no step: the next undo still takes back the coat.
        refused = call("edit_stack", summary="x", operations=[{"op": "remove", "layer": "Nope"}])
        assert "error" in refused, refused
        assert bpy.ops.ed.undo() == {"FINISHED"}
        assert layers() == [] and bpy.context.scene.frame_current == 7, layers()
        lettering()
        ownership()
    finally:
        bridge.disconnect()
    print("MCP_BLENDER_UNDO_PASS", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
