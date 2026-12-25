"""Full addon, paired paths, brush raster, edits, locks and Blender path controls."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from mcp_mesh_tools import Line, bridge, fixture, ok, open_painter, refused, sessions, setup

from open_painter.painting import stroke_raster


def main():
    open_painter.register()
    obj = fixture()
    bridge.connection = Line()
    bridge.session = sessions.Session(bpy.context, ("SET", "SCENE"))
    bridge.expires = bridge.ends = float("inf")
    ts = setup(obj)
    project = bpy.context.scene.open_painter
    assert "paint_paths" in ok("connection_status")["tools"]
    seam = dict(
        points=[[-0.78, -1.0, 1.7], [0.78, -1.0, 1.7]],
        radius=0.035,
        pattern="DASHES",
        separation=4,
        height=0.85,
        ao=0.76,
        roughness=0.44,
    )
    args = dict(id="new:seam", name="Seam")
    refused(
        "paths[1]", "paint_paths", paths=[seam, dict(seam, points=[[5, 1, 0], [6, 1, 0]])], **args
    )
    assert not project.strokes
    result = ok("paint_paths", paths=[seam], **args)
    sid = result["stroke_ids"][0]
    stroke = project.strokes[0]
    assert set(stroke.channels.split(",")) == {"AO", "HEIGHT", "ROUGHNESS"}
    assert ok("get_material", layer="new:seam")["paths"][0]["stroke"] == sid
    assert stroke.anchors and stroke.scope == ts.id
    orig = stroke.samples
    first = stroke_raster.coverage(ts, stroke, 256)
    assert first.max() > 0.92, first.max()
    refused("current set", "edit_path", stroke="unknown", changes=dict(pattern="DOTS"))
    refused(
        "leaves the surface", "edit_path", stroke=sid, changes=dict(points=[[4, 5, 8], [4, 5, 9]])
    )
    assert stroke.samples == orig
    layer = next(l for l in ts.layers if l.name == "Seam")
    ts.director_locks = json.dumps([["layers", layer.id]])
    refused("locked", "edit_path", stroke=sid, changes=dict(pattern="DOTS"))
    refused("locked", "paint_paths", paths=[seam], **args)
    ts.director_locks = "[]"
    change = ok(
        "edit_path", stroke=sid, changes=dict(pattern="DOTS", pitch=5, separation=0, radius=0.04)
    )
    assert change["samples"] == 8, change
    dots = stroke_raster.coverage(ts, stroke, 256)
    assert dots.max() > 0.9 and np.count_nonzero(dots) < np.count_nonzero(first)
    ok("undo_change")
    assert project.strokes[0].samples == orig
    np.testing.assert_allclose(stroke_raster.coverage(ts, project.strokes[0], 256), first)
    ok("edit_path", stroke=sid, changes=dict(curve="LINEAR"))
    ok("undo_change")
    ok("undo_change")
    assert not project.strokes
    made = ok(
        "paint_strokes",
        id="new:thread",
        name="Thread",
        strokes=[
            dict(
                points=seam["points"],
                radius=0.04,
                emission="#333333",
                normal=[0.5, 0.5, 1],
                opacity_value=0.6,
            )
        ],
    )
    assert made["samples"] > 50
    project.active_stroke = 0
    assert "FINISHED" in bpy.ops.open_painter.surface_path(pattern="DOTS", radius=0.04)
    assert json.loads(project.strokes[0].path_data)["pattern"] == "DOTS"
    assert "FINISHED" in bpy.ops.open_painter.surface_path(
        action="INSERT", point=1, location=(0, -1, 1.9), radius=0.04, pattern="DASHES"
    )
    assert len(json.loads(project.strokes[0].path_data)["points"]) == 3
    refused("changed since", "undo_change")
    from mathutils import Vector

    from open_painter.ui.path_tool import PathDraft

    class Projector:
        def ray(self, xy):
            return Vector((xy[0], -4, 1.8)), Vector((0, 1, 0))

    layer = next(l for l in ts.layers if l.name == "Thread")
    draft = PathDraft(bpy.context.scene, ts, layer, None, Projector())
    assert not draft.place((5, 0))
    assert draft.place((-0.7, 0)) and draft.place((0.72, 0))
    assert draft.place((0.03, 0), 1, insert=True)
    draft.settings["pattern"] = "DOTS"
    draft.radius = 0.03
    path = draft.commit(bpy.context.scene)
    assert path.path_data and path.sample_count >= 5
    revision = path.revision
    edit = PathDraft(bpy.context.scene, ts, layer, None, Projector(), path)
    assert edit.place((0.2, 0), 1) and len(edit.points) == 3
    assert path.revision == revision
    edit.commit(bpy.context.scene)
    assert path.revision > revision and abs(json.loads(path.path_data)["points"][1][0] - 0.2) < 1e-5
    ok("paint_paths", paths=[seam], id="new:stitch")
    stroke = project.strokes[-1]
    sid = stroke.id
    layer = next(item.id for item in ts.layers if item.stroke_key == stroke.layer_key)

    def pair():
        bridge.session = sessions.Session(bpy.context, ("SET", "SCENE"), ts.id)
        return [path["stroke"] for path in ok("get_material", layer=layer)["paths"]]

    # A later session goes on with a path, also after an undo, until the artist changes it.
    assert pair() == [sid]
    ok("edit_path", stroke=sid, changes=dict(pitch=6))
    assert pair() == [sid]
    assert ok("edit_path", stroke=sid, changes=dict(pitch=5))["path"]["pitch"] == 5
    ok("undo_change")
    assert json.loads(project.strokes[-1].path_data)["pitch"] == 6 and pair() == [sid]
    ok("paint_paths", paths=[dict(seam, points=[[-0.5, -1, 1], [0.5, -1, 1]])], id=layer)
    assert len(pair()) == 2
    ok("edit_path", stroke=sid, changes=dict(pitch=4))
    stroke = next(s for s in project.strokes if s.id == sid)
    stroke.flow = 0.12
    refused("artist changed", "edit_path", stroke=sid, changes=dict(pitch=3))
    refused("changed since", "undo_change")
    assert pair() == []
    refused("current set", "edit_path", stroke=sid, changes=dict(pitch=3))
    bridge.disconnect()
    print("MCP_PATHS_PASS", flush=True)


if __name__ == "__main__":
    main()
