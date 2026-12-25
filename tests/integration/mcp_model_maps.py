"""A model that brings its own maps, as one from a marketplace does: a glTF material with a packed
roughness and metallic map, and the sculpted relief in a normal map that is not in the mesh.
Dispatched as the bridge does. No network.
"""

import faulthandler
import sys
import tempfile
import traceback
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import open_painter
from open_painter.core import image_manager
from open_painter.evaluation.evaluator import LayerEvaluator
from open_painter.studio import bridge, model_maps, output_tools, workshop
from open_painter.studio import session as sessions

SIDE = 512
counter = 0


class Line:
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)

    def poll(self):
        return []

    def close(self):
        pass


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


def refused(text, tool, **args):
    result = call(tool, **args)
    assert text.lower() in result.get("error", "").lower(), (tool, result)


def picture(name, pixels, color=False):
    height, width = pixels.shape[:2]
    image = bpy.data.images.new(name, width=width, height=height, alpha=False)
    image.colorspace_settings.name = "sRGB" if color else "Non-Color"
    full = np.ones((height, width, 4), np.float32)
    full[..., : pixels.shape[2]] = pixels
    image.pixels.foreach_set(full.ravel())
    image.update()
    image.pack()
    return image


def ramp(side=64):
    """Across, up: 0 to 1 at texel centres."""
    line = (np.arange(side, dtype=np.float32) + 0.5) / side
    return np.meshgrid(line, line)


def ridge(side=256):
    """A straight ridge in the middle of the map, as a normal map holds it."""
    across, _ = ramp(side)
    slope = -np.exp(-(((across - 0.5) / 0.04) ** 2)) * (across - 0.5) * 40
    normal = np.stack([-slope, np.zeros_like(slope), np.ones_like(slope)], -1)
    return normal / np.linalg.norm(normal, axis=-1, keepdims=True) * 0.5 + 0.5


def shader(name, *, base=None, packed=None, normal=None, strength=1.0, inverted=False, tiled=False):
    """A material wired as the glTF importer wires one."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    principled = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")

    def image(picture):
        node = nodes.new("ShaderNodeTexImage")
        node.image = picture
        return node

    if base is not None:
        node = image(base)
        links.new(node.outputs["Color"], principled.inputs["Base Color"])
        if tiled:
            mapping, place = nodes.new("ShaderNodeMapping"), nodes.new("ShaderNodeTexCoord")
            mapping.inputs["Scale"].default_value = (4, 4, 4)
            links.new(place.outputs["UV"], mapping.inputs["Vector"])
            links.new(mapping.outputs["Vector"], node.inputs["Vector"])
    if packed is not None:
        split = nodes.new("ShaderNodeSeparateColor")
        links.new(image(packed).outputs["Color"], split.inputs[0])
        links.new(split.outputs["Blue"], principled.inputs["Metallic"])
        if inverted:
            turn = nodes.new("ShaderNodeInvert")
            links.new(split.outputs["Green"], turn.inputs["Color"])
            links.new(turn.outputs["Color"], principled.inputs["Roughness"])
        else:
            links.new(split.outputs["Green"], principled.inputs["Roughness"])
    if normal is not None:
        turn = nodes.new("ShaderNodeNormalMap")
        turn.inputs["Strength"].default_value = strength
        links.new(image(normal).outputs["Color"], turn.inputs["Color"])
        links.new(turn.outputs["Normal"], principled.inputs["Normal"])
    return material


def plate(name, material, x=0.0):
    """A flat square whose UV map fills the tile."""
    mesh = bpy.data.meshes.new(name)
    corners = [(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)]
    mesh.from_pydata([(a + x, b, c) for a, b, c in corners], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new(name="UVMap")
    for loop, place in zip(uv.data, [(0, 0), (1, 0), (1, 1), (0, 1)], strict=True):
        loop.uv = place
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    if material is not None:
        mesh.materials.append(material)
    return obj


def current():
    project = bpy.context.scene.open_painter
    return next(ts for ts in project.texture_sets if ts.id == bridge.session.current)


def drawn(channel):
    ts = current()
    LayerEvaluator(bpy.context.scene).evaluate_texture_set(ts.id, force=True)
    return np.array(image_manager.pixels(image_manager.output(ts, channel).image))


def layer(name):
    return next(item for item in current().layers if item.name == name)


def edit(*operations):
    return ok("edit_stack", summary="Test", operations=list(operations))


def one_material():
    """The common case: one material with a base color, a packed map and a normal map."""
    across, up = ramp()
    base = picture("crate_diff", np.stack([across, up, np.full_like(up, 0.25)], -1), color=True)
    packed = picture("crate_arm", np.stack([np.ones_like(up), up * 0.5 + 0.25, across], -1))
    normal = picture("crate_nor", ridge())
    plate("Crate", shader("Crate paint", base=base, packed=packed, normal=normal))
    made = ok(
        "create_texture_set", name="Crate", resolution=str(SIDE), objects=[dict(name="Crate")]
    )
    assert made["model_maps"] == {
        "Crate paint": dict(
            BASE_COLOR="crate_diff",
            ROUGHNESS="crate_arm (green)",
            METALLIC="crate_arm (blue)",
            NORMAL="crate_nor",
        )
    }, made
    assert "add_model_maps" in made["model_maps_note"] and "NORMAL holds" in made["model_maps_note"]
    ok("configure_texture_set", evaluation="CPU")

    # Left to itself the operation keeps the relief alone, at the bottom of the stack.
    edit(
        dict(
            op="add_layer",
            id="new:coat",
            name="Coat",
            channels=dict(BASE_COLOR="#404040", ROUGHNESS=0.5),
        )
    )
    kept = edit(dict(op="add_model_maps", id="new:own"))
    assert any("detail_normal_anchor: new:own" in note for note in kept["notes"]), kept
    own = current().layers[0]
    assert own.name == "The model's own maps" and own.publish_output
    assert [c.channel for c in own.channels if c.enabled] == ["NORMAL"]
    relief = drawn("NORMAL")
    assert np.abs(relief[SIDE // 2, :, 0] - 0.5).max() > 0.2, (
        "the ridge of the model's normal map is lost"
    )
    assert np.abs(relief[SIDE // 2, : SIDE // 4, 0] - 0.5).max() < 0.02
    flat = drawn("BASE_COLOR")
    assert np.ptp(flat[..., 0]) < 1e-3, "the color map came along unasked"

    # Wear follows that relief once a mask names the layer: by the id this session gave it.
    ok("bake_maps", maps=["AO", "CURVATURE"], settings=dict(device="CPU", samples=1))
    edit(
        dict(op="add_layer", id="new:bare", name="Bare", channels=dict(BASE_COLOR="#ffffff")),
        dict(
            op="add_mask",
            id="new:edges",
            layer="new:bare",
            values=dict(
                source="GENERATOR",
                generator="CAVITY_DIRT",
                amount=0.8,
                contrast=2,
                noise_strength=0,
                detail_normal_anchor="new:own",
                detail_normal_strength=4,
            ),
        ),
    )
    assert layer("Bare").masks[0].detail_normal_anchor == own.id + ":out"
    marked = drawn("BASE_COLOR")[SIDE // 2, :, 0]
    assert np.ptp(marked) > 0.05, "dirt does not follow the model's own relief"
    assert np.ptp(marked[: SIDE // 4]) < 0.01

    # The whole look: every map lands in its channel, the packed ones apart.
    ok("undo_change")
    ok("undo_change")
    edit(
        dict(
            op="add_model_maps",
            id="new:look",
            name="As bought",
            maps=["BASE_COLOR", "ROUGHNESS", "METALLIC", "NORMAL"],
        )
    )
    current().layers[1].visible = False  # the coat over it
    places = ((SIDE // 8, SIDE // 8), (SIDE // 2, SIDE // 4), (7 * SIDE // 8, SIDE // 2))
    rough, metal, color = (drawn(channel) for channel in ("ROUGHNESS", "METALLIC", "BASE_COLOR"))
    for row, column in places:
        assert abs(rough[row, column, 0] - (row / SIDE * 0.5 + 0.25)) < 0.02, (
            row,
            column,
            rough[row, column],
        )
        assert abs(metal[row, column, 0] - column / SIDE) < 0.02, (row, column, metal[row, column])
        red = column / SIDE  # an sRGB map: the stack works in linear light
        linear = red / 12.92 if red <= 0.04045 else ((red + 0.055) / 1.055) ** 2.4
        assert abs(color[row, column, 0] - linear) < 0.03, (row, column, color[row, column], linear)
    print("ONE_MATERIAL ok", flush=True)


def references():
    """Fields that read another layer take its id, its new: name or its plain name."""
    known = current().layers[0]
    edit(dict(op="add_layer", id="new:top", name="Top", channels=dict(ROUGHNESS=0.9)))
    for given in ("new:look", known.id, known.name, known.id + ":out", "new:look:out"):
        edit(
            dict(
                op="add_mask",
                id="new:follow",
                layer="new:top",
                values=dict(source="GENERATOR", generator="WORN_EDGES", detail_normal_anchor=given),
            )
        )
        assert layer("Top").masks[0].detail_normal_anchor == known.id + ":out", given
        edit(dict(op="remove", layer="new:top", mask="new:follow"))
        edit(
            dict(
                op="add_mask",
                id="new:follow",
                layer="new:top",
                values=dict(source="REFERENCE", reference_layer=given.removesuffix(":out")),
            )
        )
        assert layer("Top").masks[0].reference_layer == known.id, given
        edit(dict(op="remove", layer="new:top", mask="new:follow"))
    refused(
        "detail_normal_anchor: No layer Nowhere",
        "edit_stack",
        summary="x",
        operations=[
            dict(
                op="add_mask",
                id="new:lost",
                layer="new:top",
                values=dict(
                    source="GENERATOR", generator="WORN_EDGES", detail_normal_anchor="Nowhere"
                ),
            )
        ],
    )
    refused(
        "new:never has not been created",
        "edit_stack",
        summary="x",
        operations=[
            dict(
                op="add_mask",
                id="new:lost",
                layer="new:top",
                values=dict(source="REFERENCE", reference_layer="new:never"),
            )
        ],
    )
    print("REFERENCES ok", flush=True)


def several():
    """Two materials in one set: each brings its maps for its own faces."""
    up = ramp()[1]
    first = shader("Left", normal=picture("left_nor", ridge()), strength=0.5)
    second = shader(
        "Right",
        base=picture("right_diff", np.full((8, 8, 3), 0.5, np.float32), color=True),
        packed=picture("right_arm", np.stack([up, up, up], -1)),
        inverted=True,
    )
    a, b = plate("A", first, -3), plate("B", second, 3)
    for obj, left in ((a, 0.0), (b, 0.5)):  # side by side in one layout
        for loop in obj.data.uv_layers[0].data:
            loop.uv = (loop.uv[0] * 0.5 + left, loop.uv[1])
    made = ok(
        "create_texture_set",
        name="Pair",
        resolution=str(SIDE),
        objects=[dict(name="A"), dict(name="B")],
    )
    assert made["model_maps"] == {
        "Left": dict(NORMAL="left_nor"),
        "Right": dict(BASE_COLOR="right_diff", METALLIC="right_arm (blue)"),
    }, made
    ok("configure_texture_set", evaluation="CPU")
    kept = edit(dict(op="add_model_maps", id="new:own", maps=["BASE_COLOR", "ROUGHNESS", "NORMAL"]))
    assert any("ROUGHNESS of Right" in note and "Invert" in note for note in kept["notes"]), kept
    names = [item.name for item in current().layers]
    assert names == ["The model's own maps", "Left", "Right"], names
    normal = next(c for c in layer("Left").channels if c.channel == "NORMAL")
    assert abs(normal.opacity - 0.5) < 1e-6
    color = drawn("BASE_COLOR")
    middle = SIDE // 2
    assert abs(color[middle, 3 * SIDE // 4, 0] - 0.2140) < 0.01, color[middle, 3 * SIDE // 4]
    # A plain value is part of the look too: the left material's own grey, on its own half.
    assert abs(color[middle, SIDE // 4, 0] - 0.8) < 0.02, color[middle, SIDE // 4]
    relief = drawn("NORMAL")
    assert np.abs(relief[middle, : SIDE // 2, 0] - 0.5).max() > 0.08
    assert np.abs(relief[middle, SIDE // 2 + 4 :, 0] - 0.5).max() < 0.01, "a map left its own faces"
    print("SEVERAL ok", flush=True)


def nothing():
    """What cannot be kept is said, not guessed."""
    tiled = shader(
        "Tiles", base=picture("tile", np.full((8, 8, 3), 0.5, np.float32), color=True), tiled=True
    )
    plate("Floor", tiled, 9)
    made = ok(
        "create_texture_set", name="Floor", resolution=str(SIDE), objects=[dict(name="Floor")]
    )
    assert "model_maps" not in made, made
    refused(
        "bring no NORMAL image",
        "edit_stack",
        summary="x",
        operations=[dict(op="add_model_maps", id="new:own")],
    )
    refused(
        "Image Texture",
        "edit_stack",
        summary="x",
        operations=[dict(op="add_model_maps", id="new:own", maps=["BASE_COLOR"])],
    )
    plate("Bare", None, 12)
    made = ok("create_texture_set", name="Bare", resolution=str(SIDE), objects=[dict(name="Bare")])
    assert "model_maps" not in made, made

    # A new layout: the old maps no longer lie where the set reads.
    plate("Moved", shader("Moved", normal=picture("moved_nor", ridge())), 15)
    made = ok(
        "create_texture_set", name="Moved", resolution=str(SIDE), objects=[dict(name="Moved")]
    )
    assert made["model_maps"] == {"Moved": dict(NORMAL="moved_nor")}, made
    mesh = bpy.data.objects["Moved"].data
    fresh = mesh.uv_layers.new(name="Open Painter")
    fresh.active_render = True
    assert not model_maps.listed(current())
    refused(
        "no longer fits",
        "edit_stack",
        summary="x",
        operations=[dict(op="add_model_maps", id="new:own")],
    )
    print("NOTHING ok", flush=True)


def main():
    open_painter.register()
    with tempfile.TemporaryDirectory() as folder:
        output_tools.ROOT = workshop.OUTPUT = Path(folder)
        bridge.connection = Line()
        bridge.session = sessions.Session(bpy.context, ())
        bridge.expires = bridge.ends = float("inf")
        bridge.session.grants = {"SET", "SCENE"}
        try:
            one_material()
            references()
            several()
            nothing()
        finally:
            bridge.disconnect()
    print("MCP_MODEL_MAPS_PASS", flush=True)


if __name__ == "__main__":
    faulthandler.dump_traceback_later(1200, exit=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
