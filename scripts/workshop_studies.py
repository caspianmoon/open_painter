"""Generate the editable 0.19 material studies with the add-on inside Blender.

Run from the repository root via scripts/run_selected_tests.py with this file's
absolute path. WORKSHOP_SIZE selects a supported tile size. All outputs are local.
"""

# ruff: noqa: E402
import os
import sys
from pathlib import Path

import bpy
import numpy as np

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT / "src"))

import open_painter
from open_painter.core import image_manager as images
from open_painter.core import texture_set_manager as sets
from open_painter.evaluation.evaluator import LayerEvaluator
from open_painter.smart_materials import loader
from open_painter.studio.artifacts import generate
from open_painter.studio.recipe import Recipe
from open_painter.studio.render import render
from open_painter.ui.workshop import recipe as ui_recipe

KEYS = ("black_lacquer", "pebble_hide", "turned_brass", "sea_copper", "oiled_walnut", "celadon")
size = int(os.getenv("WORKSHOP_SIZE", "1024"))
dest = ROOT / ".blender-test" / "studies" / str(size)


def verify(key, source, path):
    """Re-import the actual archive and compare Blender's editable stack with its source."""
    scene = bpy.context.scene
    settings = bpy.context.window_manager.open_painter_workshop
    settings.preset = key
    settings.resolution = str(size)
    recipe = Recipe(**ui_recipe(settings))
    assert recipe.name == source.name
    assert abs(recipe.height_distance - source.height_distance) < 1e-7
    ts = sets.create(scene, source.name, size)
    ts.preview_backend = "CPU"
    sets.assign(scene, ts, bpy.context.object)
    loader.apply(ts, path / "surface.openpaintmaterial")
    assert all(
        m.image.packed_file for layer in ts.layers for m in layer.masks if m.source == "PAINT"
    )
    _, maps = render(source, size)
    evaluator = LayerEvaluator(scene)
    for channel in ("BASE_COLOR", "METALLIC", "ROUGHNESS", "HEIGHT", "AO"):
        actual = images.pixels(evaluator.evaluate_channel(ts.id, channel))[..., :3]
        if channel != "BASE_COLOR":
            actual = actual[..., 0]
        np.testing.assert_allclose(actual, maps[channel], atol=3e-5, err_msg=f"{key}/{channel}")
    sets.remove(scene, len(scene.open_painter.texture_sets) - 1)
    print("IMPORT_PASS", key, flush=True)


open_painter.register()
for key in KEYS:
    path = dest / key
    path.mkdir(parents=True, exist_ok=True)
    recipe = Recipe(preset=key, resolution=size)
    count = generate(recipe, path)
    verify(key, recipe, path)
    print("MATERIAL", key, count, (path / "surface.openpaintmaterial").stat().st_size, flush=True)
open_painter.unregister()
print("STUDIES_PASS", bpy.app.version_string, flush=True)
