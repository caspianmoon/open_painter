"""What the artist painted or locked stays as it is, whatever a paired assistant asks for.

A rule that looks only at the layer a request names has ways around it: the folder around that
layer, its place in the stack, a mask over it, the part tag it is masked by, an operator, an undo,
and a brush the artist took to something the assistant had made. Each is tried here, dispatched as
the bridge does. So is work that stops halfway: it leaves the artist's file as it was. No network.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from mcp_mesh_tools import Line, bridge, fixture, ok, open_painter, refused, sessions, setup
from ui_layout_recorder import Recorder

from open_painter.authoring import document
from open_painter.baking import history
from open_painter.baking.jobs import OP_OT_bake_queue as queue
from open_painter.core import image_manager, layer_stack
from open_painter.painting import stroke_raster, strokes
from open_painter.smart_materials import library, modules
from open_painter.studio import scene_tools, stack_tools
from open_painter.studio.values import ToolError
from open_painter.ui import bake_view

HELD = "painted or locked"
STROKE = {"points": [[0, -1, 0.1], [0, -1, 0.3]], "radius": 0.08}


def state(ts):
    """All that a refused request must leave as it was."""
    return (
        document.canonical(document.snapshot(ts)),
        [(s.id, s.layer_key, s.order, s.samples) for s in ts.id_data.open_painter.strokes],
        sorted((i.name, i.get("open_painter_pixel_revision", 0)) for i in bpy.data.images),
        ts.aging.age_years,
    )


def held(ts, text, tool, **args):
    """Refused, with nothing changed and nothing left over."""
    before = state(ts)
    refused(text, tool, **args)
    for was, now in zip(before, state(ts)):
        assert was == now, (tool, args, was, now)


def edit(*operations):
    return ok("edit_stack", summary="x", operations=list(operations))


def keep(ts, *operations, text=HELD):
    """Every one of these edits is refused, each asked for on its own."""
    for operation in operations:
        held(ts, text, "edit_stack", summary="x", operations=[operation])


def lock(ts, *paths):
    """The locks as the artist's Protect buttons write them."""
    ts.director_locks = json.dumps([list(path) for path in paths])


def named(ts, name):
    return next(layer for layer in ts.layers if layer.name == name)


def clear(ts):
    """The artist removes every layer, their own as well."""
    while len(ts.layers):
        layer_stack.remove(ts, 0)


def folders(ts):
    """A locked folder holds what lies in it: values, masks, order, what enters and what leaves."""
    edit(
        {"op": "add_layer", "id": "new:case", "name": "Case", "kind": "FOLDER"},
        {
            "op": "add_layer",
            "id": "new:coat",
            "name": "Coat",
            "parent": "new:case",
            "channels": {"ROUGHNESS": 0.4},
        },
        {
            "op": "add_layer",
            "id": "new:haze",
            "name": "Haze",
            "parent": "new:case",
            "channels": {"ROUGHNESS": 0.7},
        },
        {
            "op": "add_mask",
            "layer": "new:haze",
            "id": "new:cloud",
            "values": {"source": "PROCEDURAL", "procedural": "FBM"},
        },
        {"op": "add_layer", "id": "new:loose", "name": "Loose", "channels": {"ROUGHNESS": 0.2}},
    )
    lock(ts, ("layers", named(ts, "Case").id))
    keep(
        ts,
        {"op": "set", "layer": "new:coat", "values": {"opacity": 0.1}},
        {"op": "set", "layer": "new:haze", "mask": "new:cloud", "values": {"invert": True}},
        {"op": "remove", "layer": "new:haze", "mask": "new:cloud"},
        {"op": "remove", "layer": "new:coat"},
        {"op": "remove", "layer": "new:case"},
        {"op": "move", "layer": "new:coat", "parent": ""},
        {"op": "move", "layer": "new:coat", "above": "new:haze"},
        {"op": "move", "layer": "new:loose", "parent": "new:case"},
        {"op": "duplicate", "layer": "new:coat", "id": "new:again"},
        {
            "op": "add_layer",
            "id": "new:extra",
            "name": "Extra",
            "parent": "new:case",
            "channels": {"ROUGHNESS": 0.9},
        },
        {
            "op": "add_asset",
            "id": "new:prints",
            "asset": "effect:Fingerprints",
            "parent": "new:case",
        },
    )
    held(ts, "locked", "paint_strokes", id="new:dirt", mask_layer="new:coat", strokes=[STROKE])
    held(ts, "locked", "weather_relief", layer="new:coat")
    held(ts, HELD, "run_action", action="mask", layer="new:haze", values={"action": "DELETE"})
    # Whatever tool or operator it comes from, a change that swaps two locked layers is refused.
    before = document.snapshot(ts)
    turned = document.clone(before)
    rows = [named(ts, name).id for name in ("Coat", "Haze")]
    first, second = (i for i, layer in enumerate(turned["layers"]) if layer["id"] in rows)
    turned["layers"][first], turned["layers"][second] = (
        before["layers"][second],
        before["layers"][first],
    )
    try:
        stack_tools.guard(ts, stack_tools.off_limits(bridge.session, ts, before), before, turned)
    except ToolError as error:
        assert HELD in str(error), error
    else:
        raise AssertionError("two locked layers changed places")
    # Beside the folder everything goes on, and in it once the artist lifts the lock.
    edit({"op": "set", "layer": "new:loose", "values": {"opacity": 0.5}})
    lock(ts)
    edit({"op": "remove", "layer": "new:case"}, {"op": "remove", "layer": "new:loose"})
    assert not len(ts.layers), [layer.name for layer in ts.layers]


def operators(ts):
    """An action of the add-on follows the same rule, and what it had done by then is taken back."""
    coat = layer_stack.add(ts, "FILL", "Artist coat")
    assert "FINISHED" in bpy.ops.open_painter.mask(action="ADD", source="PAINT")
    picture = coat.masks[0].image
    painted = np.random.default_rng(3).random((picture.size[1], picture.size[0], 4), np.float32)
    image_manager.write(picture, painted)
    painted, name = image_manager.pixels(picture), picture.name
    for action in ("DELETE", "BAKE"):
        held(ts, HELD, "run_action", action="mask", layer="Artist coat", values={"action": action})
        mask = named(ts, "Artist coat").masks[0]
        assert mask.image.name == name and np.array_equal(image_manager.pixels(mask.image), painted)
    # The artist's value on a locked layer, reached through the active mask.
    fill = layer_stack.add(ts, "FILL", "Locked fill")
    assert "FINISHED" in bpy.ops.open_painter.mask(action="ADD", source="PROCEDURAL")
    lock(ts, ("layers", fill.id))
    held(ts, HELD, "run_action", action="mask", layer="Locked fill", values={"action": "DELETE"})
    lock(ts)
    ok("run_action", action="mask", layer="Locked fill", values={"action": "DELETE"})
    assert not len(named(ts, "Locked fill").masks)

    # A library folder, with a stroke layer of the artist's own in it, and then a lock on it.
    ok("bake_maps", maps=["AO", "CURVATURE"])
    assert "FINISHED" in bpy.ops.open_painter.module_insert(module="catalog:Damage")
    root = next(layer for layer in ts.layers if layer.module_id)
    root_id, inside = root.id, next(layer.id for layer in ts.layers if layer.parent_id == root.id)
    ts.active_layer = next(i for i, layer in enumerate(ts.layers) if layer.id == inside)
    touch = layer_stack.add(ts, "PAINT", "Touch-up", parent_id=root_id).id
    replace = dict(action="module_update", layer=root_id, values={"replace": True})
    held(ts, HELD, "run_action", **replace)
    assert named(ts, "Touch-up").parent_id == root_id
    layer_stack.remove(ts, next(i for i, layer in enumerate(ts.layers) if layer.id == touch))
    named(ts, next(layer.name for layer in ts.layers if layer.id == inside)).opacity = 0.37
    lock(ts, ("layers", root_id))
    held(ts, HELD, "run_action", **replace)
    assert any(abs(layer.opacity - 0.37) < 1e-6 for layer in ts.layers)
    lock(ts)
    ok("run_action", **replace)
    assert not any(abs(layer.opacity - 0.37) < 1e-6 for layer in ts.layers)

    ok("age_material", settings={"age_years": 8, "material": "CARBON_STEEL"})
    lock(ts, ("layers", ts.aging.folder_id))
    held(ts, HELD, "age_material", settings={"age_years": 30})
    held(ts, HELD, "age_material", action="REMOVE")
    lock(ts)
    ok("age_material", action="REMOVE")


def by_hand(ts, layer, key=""):
    """A stroke of the artist's own, with the add-on's brush, a little beside the last one."""
    project = ts.id_data.open_painter
    last = project.strokes[-1]
    samples = stroke_raster.unpack_samples(last.samples).copy()
    samples[:, 2] += 0.2
    settings = SimpleNamespace(
        **{
            field: getattr(last, field)
            for field in ("radius", "hardness", "projection", "reach", "roughness", "channels")
        }
    )
    return strokes.record(project, ts, layer, samples, settings, universal=False, key=key).id


def brushes(ts):
    """What the artist paints on an assistant's layer or mask makes it the artist's."""
    project = ts.id_data.open_painter
    ok("paint_strokes", id="new:grime", name="Grime", strokes=[STROKE])
    # Its own strokes leave it its own.
    ok("paint_strokes", id="new:grime", strokes=[dict(STROKE, radius=0.05)])
    edit({"op": "set", "layer": "new:grime", "values": {"opacity": 0.8}})
    grime = {"op": "set_layer", "layer_id": named(ts, "Grime").id, "values": {"opacity": 0.7}}
    ok("author_material", summary="x", commands=[grime])
    count = len(project.strokes)
    by_hand(ts, named(ts, "Grime"))
    assert len(project.strokes) == count + 1
    keep(
        ts,
        {"op": "remove", "layer": "new:grime"},
        {"op": "set", "layer": "new:grime", "values": {"opacity": 0.1}},
    )
    held(
        ts, "the artist has not painted on since", "paint_strokes", id="new:grime", strokes=[STROKE]
    )
    held(ts, "changed since", "undo_change")
    held(ts, "protected content", "author_material", summary="x", commands=[grime])

    # A painted mask, by strokes.
    edit({"op": "add_layer", "id": "new:dust", "name": "Film", "channels": {"ROUGHNESS": 0.9}})
    ok("paint_strokes", id="new:hand", mask_layer="new:dust", strokes=[STROKE])
    edit({"op": "set", "layer": "new:dust", "mask": "new:hand", "values": {"invert": True}})
    by_hand(ts, named(ts, "Film"), named(ts, "Film").masks[0].stroke_key)
    keep(
        ts,
        {"op": "remove", "layer": "new:dust", "mask": "new:hand"},
        {"op": "remove", "layer": "new:dust"},
    )
    held(
        ts,
        "the artist has not painted on since",
        "paint_strokes",
        id="new:hand",
        mask_layer="new:dust",
        strokes=[STROKE],
    )

    # And one in pixels, which a brush of Blender's paints on.
    edit(
        {"op": "add_layer", "id": "new:rim", "name": "Rim", "channels": {"ROUGHNESS": 0.3}},
        {
            "op": "add_mask",
            "layer": "new:rim",
            "id": "new:spots",
            "values": {"source": "PROCEDURAL", "procedural": "FBM"},
        },
    )
    ok("run_action", action="mask", layer="new:rim", values={"action": "BAKE"})
    mask = named(ts, "Rim").masks[0]
    assert mask.source == "PAINT" and mask.image, mask.source
    spots = mask.id
    edit({"op": "set", "layer": "new:rim", "mask": spots, "values": {"invert": True}})
    picture = named(ts, "Rim").masks[0].image
    pixels = image_manager.pixels(picture)
    pixels[:40, :40, :3] = 1
    image_manager.write(picture, pixels)
    keep(
        ts,
        {"op": "remove", "layer": "new:rim", "mask": spots},
        {"op": "remove", "layer": "new:rim"},
    )
    held(ts, HELD, "undo_change")
    held(ts, HELD, "run_action", action="mask", layer="new:rim", values={"action": "DELETE"})
    assert np.array_equal(image_manager.pixels(named(ts, "Rim").masks[0].image), pixels)
    # What stands beside it on the same layer is still the assistant's.
    edit({"op": "set", "layer": "new:rim", "values": {"opacity": 0.6}})


def surroundings(ts):
    """A folder shows its layers its own way: around the artist's painting it stays as it is."""
    edit(
        {"op": "add_layer", "id": "new:shell", "name": "Shell", "kind": "FOLDER"},
        {
            "op": "add_layer",
            "id": "new:room",
            "name": "Room",
            "kind": "FOLDER",
            "parent": "new:shell",
        },
        {
            "op": "add_layer",
            "id": "new:base",
            "name": "Base",
            "parent": "new:room",
            "channels": {"ROUGHNESS": 0.4},
        },
        {
            "op": "add_mask",
            "layer": "new:shell",
            "id": "new:patch",
            "values": {"source": "PROCEDURAL", "procedural": "FBM"},
        },
        {"op": "add_layer", "id": "new:other", "name": "Other", "channels": {"ROUGHNESS": 0.2}},
    )
    stroke = layer_stack.add(ts, "PAINT", "Marks", parent_id=named(ts, "Room").id).id
    marks = [
        {"op": "set", "layer": "new:shell", "values": {"visible": False}},
        {"op": "set", "layer": "new:room", "values": {"opacity": 0.01}},
        {"op": "set", "layer": "new:room", "values": {"blend_mode": "MULTIPLY"}},
        {"op": "set", "layer": "new:shell", "mask": "new:patch", "values": {"invert": True}},
        {"op": "remove", "layer": "new:shell", "mask": "new:patch"},
        {
            "op": "add_mask",
            "layer": "new:room",
            "id": "new:hole",
            "values": {"source": "PROCEDURAL", "procedural": "FBM"},
        },
        {
            "op": "add_effect",
            "id": "new:dim",
            "layer": "new:shell",
            "channel": "BASE_COLOR",
            "kind": "LEVELS",
        },
        {"op": "move", "layer": "new:shell", "above": "new:other"},
        {"op": "move", "layer": "new:room", "parent": ""},
        {"op": "move", "layer": stroke, "above": "new:other"},
        {"op": "move", "layer": stroke, "parent": "new:shell"},
    ]
    keep(ts, *marks[:-2])
    keep(ts, *marks[-2:], text="painted or locked by the artist and keeps its place")
    held(ts, HELD, "run_action", action="mask", layer="new:shell", values={"action": "DELETE"})
    # The same through the Material Director's commands, which have a rule of their own.
    held(
        ts,
        HELD,
        "author_material",
        summary="x",
        commands=[
            {"op": "set_layer", "layer_id": named(ts, "Shell").id, "values": {"visible": False}}
        ],
    )
    # Its neighbors in the folder are free, and so is the folder's name.
    edit(
        {"op": "set", "layer": "new:base", "values": {"opacity": 0.5}},
        {"op": "set", "layer": "new:room", "values": {"name": "Hall"}},
        {"op": "move", "layer": "new:other", "below": "new:shell"},
    )
    # A lock on a layer holds the folders around it as well.
    layer_stack.remove(ts, next(i for i, layer in enumerate(ts.layers) if layer.id == stroke))
    lock(ts, ("layers", named(ts, "Base").id))
    keep(ts, *marks[:-2])
    lock(ts)
    edit(*marks[:4])
    edit({"op": "remove", "layer": "new:shell"}, {"op": "remove", "layer": "new:other"})
    assert not len(ts.layers), [layer.name for layer in ts.layers]


def in_sight(ts):
    """A painted mask on an assistant's layer goes on showing, whatever becomes of its color."""
    edit(
        {"op": "add_layer", "id": "new:box", "name": "Box", "kind": "FOLDER"},
        {
            "op": "add_layer",
            "id": "new:tint",
            "name": "Tint",
            "parent": "new:box",
            "channels": {"ROUGHNESS": 0.4},
        },
    )
    ts.active_layer = next(i for i, layer in enumerate(ts.layers) if layer.name == "Tint")
    assert "FINISHED" in bpy.ops.open_painter.mask(action="ADD", source="PAINT")
    over = {
        "op": "add_mask",
        "layer": "new:tint",
        "id": "new:over",
        "values": {"source": "PROCEDURAL", "procedural": "FBM", "operation": "NORMAL"},
    }
    keep(
        ts,
        {"op": "set", "layer": "new:tint", "values": {"visible": False}},
        {"op": "set", "layer": "new:tint", "values": {"opacity": 0}},
        {"op": "set", "layer": "new:box", "values": {"visible": False}},
        over,
    )
    edit(
        {"op": "set", "layer": "new:tint", "values": {"opacity": 0.6}},
        {"op": "set", "layer": "new:tint", "channel": "ROUGHNESS", "values": {"value": 0.9}},
        dict(over, values=dict(over["values"], operation="MULTIPLY")),
    )
    clear(ts)


def faces(ts, name):
    stored = ts.assignments[0].object.data.attributes.get(scene_tools.PREFIX + name)
    return None if stored is None else [item.value for item in stored.data]


def tags(ts):
    """A part tag that masks the artist's layer keeps its faces; any other is free."""
    parts = {"wall": ["0"], "lid": ["1"]}

    def rules(name, chosen):
        return [{"name": name, "rules": [{"object": "Crate", "parts": chosen}]}]

    ok("tag_parts", tags=[rules(name, chosen)[0] for name, chosen in parts.items()])
    edit(
        {"op": "add_layer", "id": "new:skin", "name": "Skin", "kind": "FOLDER"},
        {
            "op": "add_mask",
            "layer": "new:skin",
            "id": "new:where",
            "values": {"source": "MESH", "mesh": {"kind": "ATTRIBUTE", "attribute": "op_tag_wall"}},
        },
        {
            "op": "add_layer",
            "id": "new:fill",
            "name": "Fill",
            "parent": "new:skin",
            "channels": {"ROUGHNESS": 0.4},
        },
    )
    marks = layer_stack.add(ts, "PAINT", "Marks", parent_id=named(ts, "Skin").id).id
    wall, lid = faces(ts, "wall"), faces(ts, "lid")
    # The second tag of the call is refused, so the first is not written either.
    held(ts, HELD, "tag_parts", tags=rules("lid", ["0"]) + rules("wall", ["1"]))
    assert (faces(ts, "wall"), faces(ts, "lid")) == (wall, lid)
    ok("tag_parts", tags=rules("lid", ["0"]))
    ok("tag_parts", tags=rules("wall", ["0", "1"]))  # painting may gain faces
    held(ts, HELD, "tag_parts", tags=rules("wall", ["0"]))
    layer_stack.remove(ts, next(i for i, layer in enumerate(ts.layers) if layer.id == marks))
    ok("tag_parts", tags=rules("wall", ["0"]))
    lock(ts, ("layers", named(ts, "Fill").id))
    held(ts, HELD, "tag_parts", tags=rules("wall", ["0", "1"]))  # and locked content may not
    lock(ts)
    # Another attribute of that name, or a mesh in Edit Mode, is noticed before anything is written.
    mesh = ts.assignments[0].object.data
    mesh.attributes.new(scene_tools.PREFIX + "worn", "FLOAT", "POINT")
    held(ts, "another attribute", "tag_parts", tags=rules("lid", ["1"]) + rules("worn", ["0"]))
    assert faces(ts, "lid") == wall, "the first tag of a refused call was written"
    mesh.attributes.remove(mesh.attributes[scene_tools.PREFIX + "worn"])
    bpy.ops.object.mode_set(mode="EDIT")
    held(ts, "Edit Mode", "tag_parts", tags=rules("lid", ["1"]))
    bpy.ops.object.mode_set(mode="OBJECT")
    assert faces(ts, "lid") == wall
    clear(ts)


def meshes(ts):
    """The add-on's own copies are what an action may apply, never a mesh of the artist's."""
    obj = ts.assignments[0].object
    bevel = obj.modifiers.new("Bevel", "BEVEL")
    pin = bpy.data.objects.new("Pin", None)
    bpy.context.scene.collection.objects.link(pin)
    bpy.context.view_layer.objects.active = pin
    obj.select_set(False)
    pin.select_set(True)
    vertices, data = len(obj.data.vertices), obj.data
    for action, text in (("APPLY", "displaced copy"), ("REPLACE_SOURCE", "artist's own mesh")):
        held(
            ts,
            text,
            "run_action",
            action="geometry_effect",
            object="Crate",
            values={"action": action},
        )
        assert obj.data == data and len(data.vertices) == vertices
        assert [item.name for item in obj.modifiers] == [bevel.name]
        assert bpy.context.view_layer.objects.active == pin and bpy.context.selected_objects == [
            pin
        ]
    obj.modifiers.remove(bevel)
    bpy.data.objects.remove(pin)


def halfway(ts):
    """An action that fails after its first half leaves neither half behind."""
    ok("bake_maps", maps=["AO", "CURVATURE"], settings={"samples": 2, "device": "CPU"})
    for _ in range(2):
        assert "FINISHED" in bpy.ops.open_painter.module_insert(module="catalog:Damage")
    first = next(layer for layer in ts.layers if layer.module_id)
    next(layer for layer in ts.layers if layer.parent_id == first.id).opacity = 0.37
    update, calls = modules.update_catalog, []

    def fails_on_the_second(*args, **options):
        calls.append(1)
        if len(calls) > 1:
            raise ValueError("This instance has no base")
        return update(*args, **options)

    everywhere = dict(
        action="module_update", layer=first.id, values={"replace": True, "all_instances": True}
    )
    modules.update_catalog = fails_on_the_second
    try:
        held(ts, "has no base", "run_action", **everywhere)
    finally:
        modules.update_catalog = update
    assert len(calls) == 2
    ok("run_action", **everywhere)
    assert not any(abs(layer.opacity - 0.37) < 1e-6 for layer in ts.layers)
    clear(ts)

    # A module of the artist's own goes by its name. The add-on's operator knows it by its file.
    root = layer_stack.add(ts, "FOLDER", "Rim rust").id
    layer_stack.add(ts, "FILL", "Rust", parent_id=root)
    ts.active_layer = next(i for i, layer in enumerate(ts.layers) if layer.id == root)
    path = library.directory(bpy.context) / "Rim rust v1.openpaintmaterial"
    assert "FINISHED" in bpy.ops.open_painter.module_save(
        filepath=str(path), module_name="Rim rust"
    )
    clear(ts)
    listed = ok("describe_fields", topic="actions")["actions"]["module_insert"]["fields"]
    assert listed == ["module: catalog:Damage | Rim rust v1"], listed
    for wrong in ("Rim rust", str(path)):
        held(
            ts,
            "choose one of catalog:Damage, Rim rust v1",
            "run_action",
            action="module_insert",
            values={"module": wrong},
        )
    ok("run_action", action="module_insert", values={"module": "Rim rust v1"})
    assert [layer.name for layer in ts.layers] == ["Rim rust", "Rust"]
    clear(ts)

    # The id of a layer that is gone names nothing, and says so.
    edit({"op": "add_layer", "id": "new:gone", "name": "Gone", "channels": {"ROUGHNESS": 0.4}})
    layer_stack.remove(ts, 0)
    keep(
        ts, {"op": "set", "layer": "new:gone", "values": {"opacity": 0.4}}, text="no layer of this"
    )

    # A layout that cannot be made leaves the rest of the request undone as well.
    lay_out, size = scene_tools.lay_out, ts.resolution

    def cannot(*args):
        raise RuntimeError("Operator bpy.ops.uv.pack_islands.poll() failed")

    scene_tools.lay_out = cannot
    try:
        held(ts, "could not be laid out", "configure_texture_set", pack=True, resolution="1024")
    finally:
        scene_tools.lay_out = lay_out
    assert ts.resolution == size
    assert [layer.name for layer in ts.assignments[0].object.data.uv_layers] == ["UVMap"]


def choices(ts):
    """The bake settings an assistant can change, as the artist would read them in Blender."""
    kept = layer_stack.snapshot(ts.bake)
    kept.pop("corrections")
    return document.canonical(kept)


def step_by_step(tool, during, **args):
    """Run a job, calling ``during`` with each stage it names, as the artist acts between them."""
    before = len(bridge.connection.sent)
    request = {"id": f"{0xABC000 + before:032x}", "tool": tool, "args": args}
    assert bridge.dispatch(request) is None
    while bridge.job is not None:
        sent = len(bridge.connection.sent)
        bridge.advance()
        for message in bridge.connection.sent[sent:]:
            if "progress" in message:
                during(message["progress"])
    return bridge.connection.sent[-1]["result"]


def bakes(ts):
    """A bake that comes to nothing leaves the artist's settings, one that ends early its maps."""
    ts.bake.samples = 7
    source = bpy.data.objects.new("Detailed", ts.assignments[0].object.data.copy())
    bpy.context.scene.collection.objects.link(source)
    row = ts.bake.high_objects.add()
    row.object, row.name = source, source.name
    identifier, session = ts.id, bridge.session
    keep_maps, undo_steps = bridge.keep_maps, []

    def noted():
        if session.landed:
            undo_steps.append(session.landed)
        keep_maps()

    def untouched(text, **asked):
        """Refused before the first map, with every setting and the last bake's record as before."""
        before = choices(ts), {key: set(value) for key, value in session.reaches.items()}
        refused(text, "bake_maps", **asked)
        assert (choices(ts), session.reaches) == before, asked
        assert not queue.running_set_id and not undo_steps, asked

    bridge.keep_maps = noted
    try:
        record = history.last(ts)
        untouched("no editable field", maps=["AO"], settings={"samples": 3, "nothing": 1})
        untouched("no mesh named", maps=["AO"], settings={"samples": 3}, sources=[{"name": "Nope"}])
        assert history.last(ts) is record, "a request that names nothing to bake is no bake"
        # The checks of the bake itself: a source the artist has deleted, and no sources at all.
        mapped = {"selected_to_active": True, "samples": 3, "ray_distance": 0.03}
        untouched("no mesh named", maps=["NORMAL"], settings=mapped, sources=[{"name": "Gone"}])
        ts.bake.high_objects.clear()
        untouched("source list is empty", maps=["NORMAL"], settings=mapped)
        assert history.last(ts)["error"], "the artist's results name a bake that failed"
        # While a bake of the artist's own runs, theirs goes on alone.
        queue.running_set_id = identifier
        before = choices(ts)
        refused("mesh-map bake", "bake_maps", maps=["AO"], settings={"samples": 3})
        assert queue.running_set_id == identifier and choices(ts) == before
        queue.running_set_id = ""

        # The artist sees an assistant's bake as a running one and can stop it between two maps.
        cpu = {"samples": 2, "device": "CPU"}

        def stop_at(stage):
            def act(progress):
                assert queue.running_set_id == identifier, progress
                if stage in progress:
                    panel = Recorder()
                    bake_view.draw_actions(panel, bpy.context, ts)
                    assert "Stop After This Map" in panel.text and "runs to its end" in panel.text
                    assert "Esc" not in panel.text, "no key reaches a bake without a window"
                    assert "FINISHED" in bpy.ops.open_painter.bake_stop()

            return act

        before = choices(ts)
        assert not len(ts.bake.high_objects), "so the source named here has to go again"
        two = dict(maps=["AO", "POSITION"], settings=cpu)
        answer = step_by_step("bake_maps", stop_at("(1 of"), **two, sources=[{"name": source.name}])
        assert answer["status"] == "Stopped" and answer["baked"] == [], answer
        assert choices(ts) == before and not undo_steps
        answer = step_by_step("bake_maps", stop_at("(2 of"), maps=["AO", "POSITION"], settings=cpu)
        assert answer["status"] == "Stopped" and answer["baked"] == ["AO"], answer
        assert ts.bake.samples == 2 and undo_steps == [1] and not session.landed
        assert history.last(ts)["stopped"] and history.last(ts)["done"] == ["AO"]
        assert not queue.running_set_id and not queue.stop_requested

        # A map that fails after others have landed: they stay, with an undo step of their own.
        def breaks(progress):
            if "(2 of" in progress:
                ts.assignments[0].object.location.x += 0.5  # what the first map was baked from

        answer = step_by_step("bake_maps", breaks, maps=["AO", "POSITION"], settings=cpu)
        assert "inputs changed" in answer["error"] and undo_steps == [1, 1], answer
        ts.assignments[0].object.location.x -= 0.5

        # The set goes while Blender bakes: another one now lies where the bake would write.
        project = bpy.context.scene.open_painter
        names = [item.name for item in project.texture_sets]

        def another(progress):
            if "(2 of" in progress:
                for index in range(40):  # until the sets no longer fit where they were
                    project.texture_sets.add().name = f"Extra {index}"

        answer = step_by_step("bake_maps", another, maps=["AO", "POSITION"], settings=cpu)
        moved = project.texture_sets[0].as_pointer()
        assert "texture sets changed" in answer["error"], (answer, moved)
        while len(project.texture_sets) > len(names):
            project.texture_sets.remove(len(project.texture_sets) - 1)
        assert not queue.running_set_id
    finally:
        bridge.keep_maps = keep_maps
        queue.running_set_id = ""
    bpy.data.objects.remove(source)


def elsewhere(ts):
    """The artist goes to another scene during an export: the set gets its own size back."""
    identifier, size, scene = ts.id, ts.resolution, bpy.context.scene
    ok(
        "edit_stack",
        summary="x",
        operations=[
            {"op": "add_layer", "id": "new:tone", "name": "Tone", "channels": {"ROUGHNESS": 0.4}}
        ],
    )
    other = bpy.data.scenes.new("Elsewhere")

    def leave(progress):
        found = next(item for item in scene.open_painter.texture_sets if item.id == identifier)
        if "Evaluating" in progress and found.resolution == "1024":
            bpy.context.window.scene = other

    answer = step_by_step("export_textures", leave, preset="UNREAL", resolution="1024")
    assert "another scene" in answer.get("error", ""), answer
    assert bpy.context.scene == other
    bpy.context.window.scene = scene
    found = next(item for item in scene.open_painter.texture_sets if item.id == identifier)
    assert found.resolution == size, (found.resolution, size)
    bpy.data.scenes.remove(other)


def leaving(ts):
    """A session that ends during a bake keeps the maps that are done, as an undo step."""
    kept, keep_maps = [], bridge.keep_maps

    def noted():
        kept.append(bridge.session.landed)
        keep_maps()

    bridge.keep_maps = noted
    try:
        request = {
            "id": "d" * 32,
            "tool": "bake_maps",
            "args": dict(maps=["AO", "POSITION"], settings={"samples": 3, "device": "CPU"}),
        }
        assert bridge.dispatch(request) is None
        while not any("(2 of" in m.get("progress", "") for m in bridge.connection.sent[-1:]):
            bridge.advance()
        bridge.disconnect()
    finally:
        bridge.keep_maps = keep_maps
    assert kept == [1] and not queue.running_set_id and bridge.session is None, kept
    assert history.last(ts)["done"] == ["AO"] and history.last(ts)["stopped"]
    assert ts.bake.samples == 3, "the settings that the finished map was baked with"


def main():
    open_painter.register()
    obj = fixture()
    bridge.connection = Line()
    bridge.session = sessions.Session(bpy.context, ("SET", "SCENE"))
    bridge.expires = bridge.ends = float("inf")
    clear(setup(obj))
    for step in (
        folders,
        surroundings,
        in_sight,
        tags,
        meshes,
        halfway,
        bakes,
        operators,
        brushes,
        elsewhere,
        leaving,
    ):
        # A step may have moved the set to another place in memory.
        step(bpy.context.scene.open_painter.texture_sets[0])
        print("MCP_PROTECTION", step.__name__, flush=True)
    print("MCP_PROTECTION_PASS", flush=True)


if __name__ == "__main__":
    main()
