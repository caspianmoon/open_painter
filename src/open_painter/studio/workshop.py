"""Main-thread authoring. Only the local artist selects the destination and editing scope."""

import secrets
import shutil
import tempfile
from pathlib import Path

import bpy
import bpy.utils.previews

from ..aging import model
from ..aging.materials import MATERIALS
from ..core import layer_stack
from ..core.project_manager import active_set
from ..core.surface_settings import FIELDS
from ..smart_materials import loader
from .artifacts import generate
from .presets import PRESETS
from .recipe import Recipe

OUTPUT = Path.home() / "OpenPainter" / "Textures"
icons = None
latest = None
preview_dir = None
status = "Ready"


def update_preview(path):
    global icons
    if bpy.app.background:
        return
    if icons is None:
        icons = bpy.utils.previews.new()
    icons.clear()
    icons.load("swatch", str(path), "IMAGE", force_reload=True)


def cleanup():
    global icons, preview_dir, latest, status
    if icons is not None:
        bpy.utils.previews.remove(icons)
        icons = None
    if preview_dir:
        preview_dir.cleanup()
        preview_dir = None
    latest = None
    status = "Ready"


def append(ts, asset, label):
    """Append a single folder. Preserve existing optical settings and active content."""
    previous = ts.active_layer
    surface = {k: getattr(ts, k) for k in FIELDS}
    start = len(ts.layers)
    ts.active_layer = max(0, start - 1)
    folder = layer_stack.add(ts, "FOLDER", label)
    folder_id = folder.id
    try:
        loader.apply(ts, asset, parent_id=folder_id)
    except Exception:
        layer_stack.remove(ts, start)
        ts.active_layer = previous
        raise
    if start:
        for k, v in surface.items():
            setattr(ts, k, v)
    ts.active_layer = start


def target_id(context):
    ts = active_set(context)
    return (context.scene.session_uid, ts.id) if ts else None


def run(context, tool, args, authorized=None):
    global preview_dir, latest, status
    if type(args) is not dict:
        raise ValueError("Invalid arguments")
    if tool == "connection_status" and not args:
        return {
            "connected": True,
            "can_apply": bool(authorized and authorized == target_id(context)),
        }
    if tool == "list_materials" and not args:
        return {"materials": {key: m.name for key, m in MATERIALS.items()}, "presets": PRESETS}
    if tool not in ("simulate_aging", "preview_texture", "create_texture"):
        raise ValueError("Unsupported request")
    allowed = {"recipe", "apply_to_set"} if tool == "create_texture" else {"recipe"}
    if (
        set(args) - allowed
        or type(args.get("recipe")) is not dict
        or type(args.get("apply_to_set", False)) is not bool
    ):
        raise ValueError("Invalid recipe envelope")
    recipe = Recipe(**args["recipe"])
    if tool == "simulate_aging":
        construction, state = recipe.simulate()
        return {
            "condition": model.label(state, construction),
            "years": recipe.years,
            "outcomes": {k: round(v, 5) for k, v in model.readout(state, construction)},
        }
    draft = tool == "preview_texture"
    apply = args.get("apply_to_set", False)
    if apply:
        if not authorized or target_id(context) != authorized:
            raise ValueError("Allow layer edits in Blender and keep the paired texture set active.")
        ts = active_set(context)
        if recipe.mesh_wear and not {"AO", "CURVATURE"} <= {
            m.kind for m in ts.baked_maps if m.image
        }:
            raise ValueError("Bake AO and curvature on the paired texture set first.")
    label = MATERIALS[recipe.material].name
    if draft:
        if preview_dir is None:
            preview_dir = tempfile.TemporaryDirectory(prefix="op-swatch-")
        destination = Path(preview_dir.name)
        generate(recipe, destination, True)
        update_preview(destination / "preview.png")
        status = f"{label} · local preview"
        return {"status": "Preview ready in Blender's Material Workshop", "size": 256}
    OUTPUT.mkdir(parents=True, exist_ok=True)
    destination = OUTPUT / (recipe.material.lower() + "-" + secrets.token_hex(6))
    staging = Path(tempfile.mkdtemp(prefix=".building-", dir=OUTPUT))
    try:
        count = generate(recipe, staging)
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    latest = destination
    if apply:
        append(ts, destination / "surface.openpaintmaterial", label + " · Workshop")
    update_preview(destination / "preview.png")
    status = f"{label} · {count} layers · {recipe.resolution}px"
    return {
        "status": "Applied in Blender" if apply else "Created locally",
        "layers": count,
        "size": recipe.resolution,
        "directory": "~/OpenPainter/Textures/" + destination.name,
        "files": [
            "surface.openpaintmaterial",
            "recipe.json",
            "preview.png",
            "base_color.png",
            "normal.png",
            "height.png",
            "metallic.png",
            "roughness.png",
            "ao.png",
            "orm.png",
        ],
        "mesh_wear": "Baked mesh masks are in the editable material only"
        if recipe.mesh_wear
        else False,
    }
