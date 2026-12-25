"""Painted rivets drive an editable multi-channel relief finish, without bakes."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from mcp_mesh_tools import Line, bridge, fixture, ok, open_painter, refused, sessions, setup
from open_painter.evaluation.mask_eval import evaluate_masks
from open_painter.evaluation.evaluator import LayerEvaluator
from open_painter.core import image_manager


def main():
    import traceback

    failed = bridge.failed

    def diagnose(name, error):
        if not isinstance(error, ValueError):
            traceback.print_exception(error)
        return failed(name, error)

    bridge.failed = diagnose
    open_painter.register()
    obj = fixture()
    bridge.connection = Line()
    bridge.session = sessions.Session(bpy.context, ("SET", "SCENE"))
    bridge.expires = bridge.ends = float("inf")
    ts = setup(obj)
    ts.preview_backend = "CPU"
    rivet = dict(
        points=[[-0.8, -1.0, 1.7], [0.8, -1.0, 1.7]],
        radius=0.08,
        pattern="DOTS",
        pitch=5,
        height=0.9,
        hardness=0.65,
    )
    path = ok("paint_paths", paths=[rivet], id="new:rivets", name="Rivets")["stroke_ids"][0]
    refused("at least one", "weather_relief", layer="new:rivets", wear=0, deposit=0, occlusion=0)
    ids = ok("weather_relief", layer="new:rivets", finish="COPPER", breakup=0)["layers"]
    assert not ts.baked_maps

    def coverage(key):
        layer = next(lay for lay in ts.layers if lay.id == ids[key])
        assert layer.parent_id == ids["folder"]
        return evaluate_masks(ts, layer, 512, 0, 512, {}, {})

    wear, soil, shadow = [coverage(k) for k in ("wear", "deposit", "occlusion")]
    print("PEAKS", wear.max(), soil.max(), shadow.max(), flush=True)
    assert min(wear.max(), soil.max(), shadow.max()) > 0.2
    assert (wear * soil).max() < 1e-4
    assert wear[:20].max() < 1e-4 and shadow[:20].max() < 1e-4

    def ambient():
        LayerEvaluator(bpy.context.scene).evaluate_channel(ts.id, "AO")
        return image_manager.pixels(image_manager.output(ts, "AO").image)[..., 0]

    ao = ambient()
    assert ao.min() < 0.84 and ao.max() == 1.0, (ao.min(), ao.max())
    measure = dict(
        layer=ids["folder"], channels=["BASE_COLOR", "HEIGHT", "NORMAL", "AO", "METALLIC"]
    )
    refused("See its renders", "measure_material", **measure)
    bridge.session.grants.add("VIEWS")
    serial = ts.edit_serial
    report = ok("measure_material", **measure)
    assert ts.edit_serial == serial
    assert 0 < report["texels"] < 256**2, report
    assert report["channels"]["NORMAL"]["tilt_degrees"]["max"] < 0.01
    assert report["channels"]["AO"]["contribution"]["changed"] > 0, report
    assert report["channels"]["HEIGHT"]["contribution"]["changed"] == 0
    assert report["channels"]["BASE_COLOR"]["contribution"]["changed"] > 0
    assert ok("measure_material", **measure, bounds=[0.26, 0.01, 0.45, 0.24])["notes"]
    refused("increasing", "measure_material", **measure, bounds=[1.0, 1.0, 0.0, 0.0])
    refused("No assigned", "measure_material", **measure, bounds=[0.0, 0.245, 1.0, 0.255])
    ok("edit_path", stroke=path, changes={"pattern": "LINE"})
    assert np.count_nonzero(coverage("wear") > 0.3) > np.count_nonzero(wear > 0.3)
    assert not np.allclose(ao, ambient())
    ok("undo_change")
    np.testing.assert_allclose(coverage("wear"), wear)
    ok("undo_change")
    assert all(lay.id not in ids.values() for lay in ts.layers)
    ts.active_layer = next(i for i, lay in enumerate(ts.layers) if lay.name == "Rivets")
    assert "FINISHED" in bpy.ops.open_painter.weather_relief(finish="LEATHER", wear=0.0)
    assert ts.layers[ts.active_layer].name == "Burnished leather relief"
    bridge.disconnect()
    print("RELIEF_FINISH_PASS", flush=True)


if __name__ == "__main__":
    main()
