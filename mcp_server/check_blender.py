"""Check local material generation, editable masks and transfer in isolated Blender."""

import os
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
OUT = ROOT / ".blender-test" / "mcp"


def prepare():
    from open_painter.studio.artifacts import material
    from open_painter.studio.recipe import Recipe
    from open_painter.studio.render import render

    OUT.mkdir(parents=True, exist_ok=True)
    recipe = Recipe(
        material="CARBON_STEEL",
        paint="OIL_PAINT",
        primer="EPOXY_PRIMER",
        environment="COASTAL",
        years=7,
        pattern="panels",
        seed=448,
        layers=[
            {"name": "Raised areas", "height": 0.9, "mask": "grain"},
            {
                "name": "Tint",
                "color": "#D98B34",
                "mask": "cavities",
                "blend": "MULTIPLY",
                "opacity": 0.6,
                "height_gate": "below",
                "level": 0.68,
                "feather": 0.12,
            },
        ],
    )
    layers, maps = render(recipe, 512)
    np.savez(OUT / "channels.npz", **maps)
    for mesh in (True, False):
        recipe.mesh_wear = mesh
        payload = material(recipe, layers, maps["AO"])
        (OUT / f"{mesh}.openpaintmaterial").write_bytes(payload)


def verify():
    import bpy

    import open_painter
    from open_painter.baking.bake_manager import bake_selected
    from open_painter.core import image_manager as images
    from open_painter.core import texture_set_manager as sets
    from open_painter.evaluation.evaluator import LayerEvaluator
    from open_painter.export.exporter import _Channels
    from open_painter.smart_materials import loader

    open_painter.register()
    print("BLENDER_NETWORK_PREFERENCE", bpy.app.online_access, flush=True)
    prepare()
    scene = bpy.context.scene
    ts = sets.create(scene, "Imported", 512)
    ts.preview_backend = "CPU"
    sets.assign(scene, ts, bpy.context.object)
    loader.apply(ts, OUT / "False.openpaintmaterial")
    assert all(
        m.image.packed_file for layer in ts.layers for m in layer.masks if m.source == "PAINT"
    )
    ref = np.load(OUT / "channels.npz", allow_pickle=False)
    evaluator = LayerEvaluator(scene)

    def channel(key):
        return images.pixels(evaluator.evaluate_channel(ts.id, key))[..., :3].copy()

    for key in ("BASE_COLOR", "METALLIC", "ROUGHNESS", "HEIGHT", "AO"):
        actual = channel(key)
        if key != "BASE_COLOR":
            actual = actual[..., 0]
        print(key, "max error", np.max(np.abs(actual - ref[key])), flush=True)
        np.testing.assert_allclose(actual, ref[key], atol=3e-5)
    ao = _Channels(ts, 512, 0, 1).resampled("AO")[..., 0]
    assert np.min(ao - ref["AO"]) < -0.001
    # Only change the underlying height. The live reference should move the tint.
    ts.layers[-3].visible = False
    assert np.max(np.abs(channel("BASE_COLOR") - ref["BASE_COLOR"])) > 0.001
    # Bake the real cube. Compare specifically against the edge layer so the
    # presence of a second generated stack or a dirt mask cannot hide a failure.
    ts.bake.device = "CPU"
    ts.bake.ao = ts.bake.curvature = True
    ts.bake.normal = ts.bake.selected_to_active = False
    ts.bake.samples = 4
    bake_selected(bpy.context, ts)
    baked = {m.kind: m.image for m in ts.baked_maps}
    assert "AO" in baked
    curvature = images.pixels(baked["CURVATURE"])[..., 0].copy()
    loader.apply(ts, OUT / "True.openpaintmaterial")
    assert ts.layers[-2].masks[0].generator == "EDGE_WEAR"
    assert ts.layers[-1].masks[0].generator == "DIRT"
    ts.layers[-1].visible = False
    worn = channel("BASE_COLOR")
    ts.layers[-2].visible = False
    delta = np.max(np.abs(worn - channel("BASE_COLOR")), axis=-1)
    print("Mesh wear", delta.max(), "flat", delta[curvature == 0].max(), flush=True)
    assert delta.max() > 0.01
    assert delta[curvature == 0].max() < 1e-5
    from open_painter.studio import workshop

    workshop.OUTPUT = OUT / "artist-output"
    assert not bpy.app.timers.is_registered(open_painter.registration.bridge.tick)
    options = bpy.context.window_manager.open_painter_workshop
    options.preset = "kintsugi"
    options.resolution = "256"
    options.overlay = "rings"
    old_ids = [layer.id for layer in ts.layers]
    for action in ("PREVIEW", "APPLY"):
        assert bpy.ops.open_painter.workshop_generate(action=action) == {"FINISHED"}
    assert [layer.id for layer in ts.layers][: len(old_ids)] == old_ids
    assert ts.layers[len(old_ids)].type == "FOLDER"
    assert ts.layers[-1].parent_id == ts.layers[len(old_ids)].id
    assert (workshop.latest / "height.png").read_bytes()[24] == 16
    assert np.isfinite(channel("BASE_COLOR")).all()
    print("WORKSHOP_PASS", workshop.latest, flush=True)
    open_painter.unregister()
    print("MCP_BLENDER_PASS", flush=True)


if __name__ == "__main__":
    if "bpy" in sys.modules:
        package = os.getenv("OP_MCP_TEST_ZIP")
        if package:
            with tempfile.TemporaryDirectory() as temp:
                with ZipFile(package) as archive:
                    archive.extractall(Path(temp) / "open_painter")
                sys.path.insert(0, temp)
                import open_painter

                assert Path(open_painter.__file__).is_relative_to(temp)
                verify()
        else:
            verify()
