"""A decal without an Empty, as an assistant adds it, on a live set whose resolution changes.

The frame such a decal keeps was no geometry reader to the caches: with nothing else on the set
that reads where the model stands, the rasters of the old resolution stayed, and the reference
evaluator, which exports use, failed or drew the label where the model had been.
"""

import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests/integration")]
from engine_parity import compare, ready
from mcp_mesh_tools import Line, bridge, fixture, ok, open_painter, refused, sessions, setup  # noqa: F401
from open_painter.core import image_manager
from open_painter.evaluation import dependencies
from open_painter.evaluation.evaluator import LayerEvaluator

FRAME = {"origin": [0, -1.25, 1], "axis_u": [1, 0, 0], "axis_v": [0, 0, 1], "extent": [0.9, 0.6]}
ART = [
    {"rect": [0, 0, 1, 1], "color": "#ffffff"},
    {"text": "LOT 7", "at": [0.5, 0.45], "size": 0.35, "color": "#000000"},
]


def current():
    """The texture set as Blender holds it now: an undo replaces every reference to it."""
    return bpy.context.scene.open_painter.texture_sets[0]


def agree(label, resolution):
    """The live engine shows what the reference evaluator writes, at this resolution."""
    ts, scene = current(), bpy.context.scene
    assert ts.resolution == resolution, (label, ts.resolution)
    ready(scene, ts)
    worst = max(compare(label, scene, ts).values())
    ready(scene, ts)
    return worst


def label_rows():
    """How much of the set's roughness the label's own value covers, by the reference."""
    ts = current()
    LayerEvaluator(bpy.context.scene).evaluate_channel(ts.id, "ROUGHNESS")
    values = image_manager.pixels(image_manager.output(ts, "ROUGHNESS").image)[..., 0]
    return float((abs(values - 0.3) < 0.01).mean())


def main():
    open_painter.register()
    from open_painter.evaluation.engine import runtime

    runtime.PRECISE = True
    obj = fixture()
    bridge.connection = Line()
    bridge.session = sessions.Session(bpy.context, ("SET", "SCENE"))
    bridge.expires = bridge.ends = float("inf")
    ts = setup(obj)
    ok("configure_texture_set", evaluation="LIVE")
    bpy.ops.ed.undo_push(message="Start")  # the undo system is off in the background until then
    ok(
        "edit_stack",
        summary="Base",
        operations=[
            {"op": "add_layer", "id": "new:base", "name": "Base", "channels": {"ROUGHNESS": 0.6}}
        ],
    )
    assert not dependencies.uses_geometry(ts), "the fixture reads the geometry already"
    decal = {"op": "add_decal", "id": "new:label", "name": "Label", "frame": FRAME, "art": ART}
    ok("edit_stack", summary="Label", operations=[{**decal, "roughness": 0.3}])
    assert dependencies.uses_geometry(ts) and dependencies.uses_placement(ts)

    worst = [agree("as made", "512")]
    share = label_rows()
    assert share > 0.01, share
    ok("configure_texture_set", resolution="1024")
    worst.append(agree("larger", "1024"))
    assert abs(label_rows() - share) < 0.1 * share
    for name, step, resolution in (
        ("undone", bpy.ops.ed.undo, "512"),
        ("redone", bpy.ops.ed.redo, "1024"),
        ("undone again", bpy.ops.ed.undo, "512"),
    ):
        assert step() == {"FINISHED"}
        worst.append(agree(name, resolution))
    for resolution in ("SET", "1024"):
        assert ok("export_textures", preset="UNREAL", resolution=resolution)["status"] == "Exported"
    assert current().resolution == "512" and abs(label_rows() - share) < 0.1 * share

    # Its frame stands in the scene, so a set whose model moved is evaluated anew.
    ready(bpy.context.scene, current())
    bpy.data.objects["Crate"].location.x += 5
    bpy.context.view_layer.update()
    dependencies._candidates.add(bpy.context.scene.as_pointer())
    dependencies.refresh(bpy.context.scene)
    worst.append(agree("moved", "512"))
    assert label_rows() == 0
    bridge.disconnect()
    print(f"DECAL_RESOLUTION_PASS live against reference {max(worst):.5f}", flush=True)


if __name__ == "__main__":
    main()
