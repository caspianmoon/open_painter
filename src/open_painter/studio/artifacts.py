"""Package a portable Open Painter stack alongside engine-ready PBR maps."""

import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile, ZipInfo

import bpy
import numpy as np

from ..aging.materials import MATERIALS
from ..evaluation.anchors import output_id
from ..export.image_writer import write
from ..smart_materials.format import VERSION
from .render import Fill, preview, render


def rgba(data):
    pixels = np.ones((*data.shape[:2], 4), np.float32)
    pixels[..., :3] = data if data.ndim == 3 else data[..., None]
    return pixels


def png(path, data, srgb=False, bits=8):
    write(path, rgba(data[::-1]), bits=bits, srgb=srgb)


def material(recipe, layers, ao):
    """Use Blender's own lossless OpenEXR writer, one reused canvas per stack."""
    n = len(ao)
    scene = bpy.data.scenes.new("Workshop encoder")
    image = None
    try:
        fmt = scene.render.image_settings
        fmt.file_format = "OPEN_EXR"
        fmt.color_mode = "RGB"
        fmt.color_depth = "32"
        fmt.exr_codec = "ZIP"
        image = bpy.data.images.new(
            "Workshop mask", width=n, height=n, float_buffer=True, alpha=True
        )
        image.colorspace_settings.name = "Non-Color"
        with TemporaryDirectory(prefix="op-workshop-") as directory:
            target = Path(directory) / "mask.exr"

            def exr(data):
                image.pixels.foreach_set(rgba(data).ravel())
                image.update()
                image.save_render(str(target), scene=scene)
                return target.read_bytes()

            return pack(recipe, layers, ao, exr)
    finally:
        if image:
            bpy.data.images.remove(image)
        bpy.data.scenes.remove(scene)


def archive(files):
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_STORED) as z:
        for name, data in files.items():
            z.writestr(ZipInfo(name), data)  # fixed timestamp for reproducible downloads
    return out.getvalue()


def pack(recipe, layers, ao, exr):
    """Native fills retain channel controls, opacity, blend mode and painted masks."""
    assets = {}
    records = []
    substrate = MATERIALS[recipe.material]

    def asset(data):
        path = f"assets/{len(assets):04d}.exr"
        assets[path] = exr(data)
        return {"asset": path, "colorspace": "Non-Color"}

    def append(layer, generator=None):
        key = f"fill-{len(records)}"
        channels = []
        for channel, value in layer.channels.items():
            entry = {"channel": channel, "enabled": True}
            if channel == "BASE_COLOR":
                entry["color"] = [*map(float, value), 1]
            elif channel == "AO":
                entry["image"] = asset(value)
            else:
                entry["value"] = float(value)
            channels.append(entry)
        masks = []
        if generator is not None:
            masks.append({"source": "GENERATOR", **generator})
        elif layer.mask is not None:
            masks.append({"source": "PAINT", "image": asset(layer.mask)})
        if masks:
            masks[0].update(id=key + "-mask", name=layer.name, operation="NORMAL", enabled=True)
        if layer.gate:
            low, high, invert = layer.gate
            previous = records[-1]
            previous["publish_output"] = True
            masks.append(
                {
                    "id": key + "-height",
                    "name": "Height underneath",
                    "source": "REFERENCE",
                    "reference_anchor": output_id(previous["id"]),
                    "reference_channel": "HEIGHT",
                    "black": low,
                    "white": high,
                    "invert": invert,
                    "enabled": True,
                    "operation": "MULTIPLY" if masks else "NORMAL",
                }
            )
        records.append(
            {
                "type": "FILL",
                "name": layer.name,
                "id": key,
                "visible": True,
                "opacity": layer.opacity,
                "blend_mode": layer.mode,
                "channels": channels,
                "masks": masks,
            }
        )

    for layer in layers:
        append(layer)
    append(Fill("Height occlusion", {"AO": ao}, mode="MULTIPLY"))
    if recipe.mesh_wear:
        # These read the destination mesh. The tile has no geometry to bake.
        append(
            Fill(
                "Exposed edges",
                {
                    "BASE_COLOR": substrate.color,
                    "ROUGHNESS": 0.28,
                    "METALLIC": substrate.metallic,
                    "HEIGHT": 0.48,
                },
            ),
            dict(
                generator="EDGE_WEAR",
                amount=recipe.wear,
                contrast=1.8,
                seed=recipe.seed,
                noise_strength=0.72,
                noise_scale=42,
            ),
        )
        append(
            Fill(
                "Sheltered dirt",
                {"BASE_COLOR": (0.052, 0.034, 0.021), "ROUGHNESS": 0.89, "METALLIC": 0},
                opacity=0.64,
            ),
            dict(generator="DIRT", amount=0.64, contrast=1.4, seed=recipe.seed, noise_scale=25),
        )
    doc = {
        "format_version": VERSION,
        "name": substrate.name,
        "layers": records,
        "surface": {"height_distance": recipe.height_distance},
    }
    return archive({"material.json": json.dumps(doc, allow_nan=False).encode(), **assets})


def generate(recipe, destination, draft=False):
    """All paths belong to the local add-on. The caller supplies a fresh folder."""
    layers, maps = render(recipe, 256 if draft else recipe.resolution)
    tile = preview(maps)
    factor = len(tile) // 256
    tile = tile.reshape(256, factor, 256, factor, 3).mean(axis=(1, 3))
    png(destination / "preview.png", tile, srgb=True)
    if not draft:
        if recipe.normal == "DirectX":
            maps["NORMAL"][..., 1] = 1 - maps["NORMAL"][..., 1]
        for key, values in maps.items():
            png(
                destination / (key.lower() + ".png"),
                values,
                srgb=key == "BASE_COLOR",
                bits=16 if key == "HEIGHT" else 8,
            )
        png(
            destination / "orm.png",
            np.stack([maps[k] for k in ("AO", "ROUGHNESS", "METALLIC")], -1),
        )
        (destination / "surface.openpaintmaterial").write_bytes(
            material(recipe, layers, maps["AO"])
        )
        (destination / "recipe.json").write_text(recipe.serialize(), encoding="utf-8")
    return len(layers) + 1 + 2 * int(recipe.mesh_wear)
