"""One recipe, two readers: the library inserts it as layers, an assistant as records. Both agree.

Also what the painted recipes rest on: masks of two layers that draw the same marks, single
channels with a pattern of their own, and what a recipe may say about either."""

import copy
import sys
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import open_painter
from open_painter.authoring import assets
from open_painter.authoring.schema import AuthoringError
from open_painter.baking.bake_manager import register_map
from open_painter.core import image_manager as images
from open_painter.core import layer_stack as stack
from open_painter.core import texture_set_manager as sets
from open_painter.smart_materials import composer
from open_painter.smart_materials.catalog import CATALOG, chipped, layer, mask, patches

open_painter.register()
scene = bpy.context.scene
ts = sets.create(scene, "Recipe interpreters", 512)
SIDE = 256

# A cube corner's worth of maps: a ridge along two edges, shaded recesses, everything facing a little up.
v, u = np.meshgrid((np.arange(SIDE) + 0.5) / SIDE, (np.arange(SIDE) + 0.5) / SIDE, indexing="ij")
ridge = np.exp(-((np.minimum(np.abs(u - 0.3), np.abs(v - 0.6)) / 0.02) ** 2))


def flat(values):
    pixels = np.ones((SIDE, SIDE, 4), np.float32)
    pixels[..., :3] = np.asarray(values, np.float32).reshape(*np.shape(values)[:2], -1)
    return pixels


available = {}
for kind, pixels in dict(
    CURVATURE=flat(0.5 + 0.4 * ridge),
    AO=flat(1 - 0.7 * np.exp(-(((u - 0.7) / 0.1) ** 2))),
    POSITION=flat(np.stack((u, v, 1 - v), -1)),
    BEVEL_MASK=flat(ridge),
    WORLD_NORMAL=flat(
        np.stack((np.full_like(u, 0.5), np.full_like(u, 0.4), np.full_like(u, 0.85)), -1)
    ),
    BEVEL_NORMAL=flat(np.stack((np.full_like(u, 0.5), np.full_like(u, 0.5), np.ones_like(u)), -1)),
).items():
    image = images.create("synthetic " + kind, SIDE, (0, 0, 0, 1))
    images.write(image, pixels)
    register_map(ts, kind, image)
    available[kind] = image.name

PROP = (
    "enabled",
    "color",
    "value",
    "projection",
    "triplanar_hardness",
    "procedural",
    "procedural_scale",
    "procedural_seed",
    "procedural_detail",
    "procedural_height",
    "scale",
)
MASK = (
    "source",
    "generator",
    "map_type",
    "operation",
    "amount",
    "noise_scale",
    "noise_strength",
    "contrast",
    "seed",
    "invert",
    "black",
    "white",
    "strength",
    "edge_size",
    "projection",
    "triplanar_hardness",
    "procedural",
    "scale",
)


def plain(value):
    return (
        [round(float(item), 5) for item in value]
        if hasattr(value, "__len__") and not isinstance(value, str)
        else round(value, 5)
        if isinstance(value, float)
        else value
    )


def picture(value):
    """The library picture a layer or a record reads, whichever way it names it."""
    if isinstance(value, dict):
        return value["$source"]
    return value.get("open_painter_generated_source") if value else None


def compare(name, made, told):
    assert made.name == told["name"] and abs(made.opacity - told["opacity"]) < 1e-6, name
    assert made.blend_mode == told["blend_mode"], (name, made.blend_mode, told["blend_mode"])
    props = {prop["channel"]: prop for prop in told["channels"]}
    for prop in made.channels:
        other = props[prop.channel]
        assert prop.enabled == other["enabled"], (name, made.name, prop.channel)
        if not prop.enabled:
            continue
        # A channel without a pattern of its own keeps whatever amounts it was born with.
        fields = (
            PROP
            if prop.channel in {"BASE_COLOR", "ROUGHNESS", "HEIGHT"}
            and not (prop.channel == "HEIGHT" and not prop.procedural and not prop.detail_image)
            else PROP[:5]
        )
        for field in fields:
            assert plain(getattr(prop, field)) == plain(other[field]), (
                name,
                made.name,
                prop.channel,
                field,
                plain(getattr(prop, field)),
                plain(other[field]),
            )
        assert picture(prop.detail_image) == picture(other["detail_image"]), (
            name,
            made.name,
            prop.channel,
        )
        assert [(e.kind, plain(e.output_black), plain(e.output_white)) for e in prop.effects] == [
            (e["kind"], plain(e["output_black"]), plain(e["output_white"]))
            for e in other["effects"]
        ], (name, made.name)
    assert len(made.masks) == len(told["masks"]), (name, made.name)
    for item, other in zip(made.masks, told["masks"]):
        for field in MASK:
            assert plain(getattr(item, field)) == plain(other[field]), (
                name,
                made.name,
                field,
                plain(getattr(item, field)),
                plain(other[field]),
            )
        assert picture(item.image) == picture(other["image"]), (name, made.name)


for identifier, data in assets.records().items():
    kind, name = identifier.split(":", 1)
    if data.get("modules"):
        # An assistant inserts these through the library's own button (edit_stack, add_asset).
        try:
            assets.expand(identifier, "root", "", 5, "BAKED", str, available)
        except AuthoringError:
            continue
        raise AssertionError(f"{name}: compare its nested modules too")
    ts.layers.clear()
    ts.active_layer = 0
    numbers = iter(range(10000))
    told = [
        record
        for record in assets.expand(
            identifier, "root", "", 5, "BAKED", lambda role: f"{role}-{next(numbers)}", available
        )
        if record["type"] != "FOLDER"
    ]
    if kind != "effect":
        folder = (
            composer.apply(ts, name, 5)
            if kind == "material"
            else composer.apply_document(ts, data, name, 5)
        )
        made = [item for item in ts.layers if item.parent_id == folder.id]
    else:
        made = [composer.apply_effect(ts, name, 5)]
    assert len(made) == len(told) == len(data["layers"]), name
    for one, other in zip(made, told):
        compare(name, one, other)
print("INTERPRETERS_PASS", len(assets.records()), flush=True)

# A channel with its own pattern reads that and not the layer's; the others keep the layer's.
document = {
    "layers": [
        layer(
            "Mottled",
            (0.4, 0.3, 0.2),
            0.5,
            procedural="FBM",
            scale=9,
            detail=0.3,
            height=0.01,
            fields={"BASE_COLOR": ("GRUNGE_FINE", 21, 0.8)},
        )
    ]
}
composer.validate(document)
ts.layers.clear()
ts.active_layer = 0
folder = composer.apply_document(ts, document, "Own patterns", seed=3)
made = next(item for item in ts.layers if item.parent_id == folder.id)
read = {
    key: (prop.procedural, round(prop.procedural_scale, 4), round(prop.procedural_detail, 4))
    for key in ("BASE_COLOR", "ROUGHNESS")
    for prop in (stack.channel_for(made, key),)
}
assert read == {"BASE_COLOR": ("GRUNGE_FINE", 21, 0.8), "ROUGHNESS": ("FBM", 9, 0.3)}, read

# ``seed_step`` counts from the layer's own seed: none is its first mask's, one the next layer's.
stride, seed = composer.SEED_STRIDE, 1_000_000
assert [
    composer.mask_fields(patches(4, 0.4, 0.6, seed_step=step), 1, seed)["seed"] - seed
    for step in (-1, 0, 1)
] == [-stride, 0, stride]
assert composer.mask_fields(patches(4, 0.4, 0.6), 1, seed)["seed"] == seed + stride, (
    "a second mask draws its own marks"
)
assert composer.mask_fields(patches(4, 0.4, 0.6, seed=7, seed_step=1), 1, seed)["seed"] == 7, (
    "a fixed seed wins"
)

good = layer(
    "Coat",
    (0.1, 0.1, 0.1),
    0.5,
    fields={"HEIGHT": ("ORANGE_PEEL", 60, 1)},
    height_range=(0.51, 0.513),
    mask=chipped(0.2, 64),
)
composer.validate({"layers": [good]})
for change in (
    dict(channel_procedurals={"METALLIC": {"id": "FBM", "scale": 4, "detail": 1}}),
    dict(channel_procedurals={"HEIGHT": {"id": "NO_SUCH_PATTERN", "scale": 4, "detail": 1}}),
    dict(channel_procedurals={"HEIGHT": {"id": "FBM", "scale": 0, "detail": 1}}),
    dict(
        channel_procedurals={"ROUGHNESS": {"id": "FBM", "scale": 4, "detail": 1}}
    ),  # nothing left to fill height_range
    dict(mask=mask("NOISE", procedural="CLOUD", seed_step=0.5)),
    dict(mask=mask("NOISE", procedural="CLOUD", seed_step=400)),
):
    spec = copy.deepcopy(good)
    spec.update(change)
    try:
        composer.validate({"layers": [spec]})
    except ValueError:
        continue
    raise AssertionError(f"accepted {change}")
assert len(CATALOG) == 50
print("RECIPE_INTERPRETERS_PASS", flush=True)
