"""Scene setup for paired assistants: texture sets, named parts and mesh maps."""

import math
import re
from contextlib import contextmanager
from types import SimpleNamespace

import bpy
import numpy as np

from ..geometry import pieces
from .contract import MAPS
from .session import meshes, unit
from .values import ToolError, assign, message
from .visibility import Layout

PREFIX = "op_tag_"
# Space between UV islands as a fraction of the texture, widest first. Four texels at 1024 suit
# a model of a few dozen islands. A model in thousands of pieces loses most of its texture to
# margins that wide, so its layout is packed again, tighter, until the texture is used well.
ISLAND_MARGINS = (0.004, 0.002, 0.001)
WELL_PACKED = 0.4
# Share of the texture above which packing the islands' boxes is good enough: at best a tenth
# more texels per metre would come of the slow packing by outline.
SNUG = 0.6
# The UV map that configure_texture_set pack and unwrap give each mesh of a set, and the most
# UV maps Blender keeps on one mesh.
PACKED = "Open Painter"
UV_MAPS = 8
# Islands pack tighter by their outlines than by their boxes, and far slower on a dense model.
OUTLINED_FACES = 60_000


def rounded(values, digits=4):
    return [round(float(v), digits) for v in values]


def decimals(across):
    """Decimal places that keep four digits of a model this large: a millimetre on a building
    and ten micrometres on a pistol, whose screws would otherwise all measure 0.0."""
    return min(max(4 - math.floor(math.log10(across)), 2), 7) if across > 0 else 4


def world_vertices(obj):
    points = np.empty((len(obj.data.vertices), 3), np.float32)
    obj.data.vertices.foreach_get("co", points.ravel())
    matrix = np.asarray(obj.matrix_world, np.float64)
    return points @ matrix[:3, :3].T + matrix[:3, 3]


# The library's grain, wear and relief are drawn for a model about this many scene units across
# (its previews use a two-unit ball). Triplanar patterns repeat per scene unit and relief depth is
# a scene length, so both are fitted to the model: the look is the same on a mug and on a truck.
DESIGN_SPAN = 2.0
# From this size up, a stack deeper than this is moved to the CPU evaluator when it is resized.
HEAVY_SIDE, HEAVY_LAYERS = 4096, 8
RELIEF = 0.05  # a new set's height distance, for a model DESIGN_SPAN across


def span(ts):
    """The longest side of the set's meshes in scene units."""
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    for obj in dict.fromkeys(ref.object for ref in ts.assignments if ref.object):
        if obj.type == "MESH" and len(obj.data.vertices):
            points = world_vertices(obj)
            low, high = np.minimum(low, points.min(0)), np.maximum(high, points.max(0))
    size = float((high - low).max()) if np.isfinite(low).all() else 0.0
    return size if size > 1e-9 else DESIGN_SPAN


def fit(ts):
    """How many times finer than drawn a library pattern must repeat to suit this model."""
    return DESIGN_SPAN / span(ts)


# Bake settings that are scene lengths: the edge width of the curvature maps, the bevel radius,
# and how far a bake from a high-poly source looks. Their factory values suit a model
# DESIGN_SPAN across.
BAKE_REACHES = ("mean_curvature_distance", "bevel_radius", "ray_distance", "cage_extrusion")


# A bake from high-poly sources casts its rays from a cage outside the game mesh and lets them
# travel on below its surface. Blender measures the ray limit from the cage, so equal distances
# stop every ray at the surface, and whatever the high-poly cuts below it (engraving, grooves,
# checkering) stays flat. Both are measured from the gap between the two models, with this
# much of the model's size to spare: a cage wider than the gap starts rays beyond thin parts
# and inside neighbouring ones. Neither is more than these shares of the model's size, the
# customary distances, which also stand in when nothing can be measured.
PROJECT_SPARE, PROJECT_MARGIN = 0.0005, 1.15
PROJECT_FRONT, PROJECT_REAR = 0.01, 0.02
PROJECT_LIMIT = 0.05
PROJECTION = ("ray_distance", "cage_extrusion", "separate_cage_distance")


def measure_projection(ts):
    """How far the high-poly sources stand from the set's meshes at most, as a bake ray travels,
    and on which mesh: dict(outside, outside_on, inside, inside_on) in scene units; None when
    it cannot be measured."""
    from ..baking import diagnostics

    try:
        gaps = diagnostics.source_gap(ts, PROJECT_LIMIT * span(ts))
    except Exception:  # an unreadable source is the bake's own error to report
        return None
    if not gaps:
        return None
    outside_on, outside = max(
        ((low.name, gap[0]) for low, gap in gaps.items()), key=lambda item: item[1]
    )
    inside_on, inside = max(
        ((low.name, gap[1]) for low, gap in gaps.items()), key=lambda item: item[1]
    )
    return dict(outside=outside, outside_on=outside_on, inside=inside, inside_on=inside_on)


def fit_projection(ts, gap, given=(), mine=None):
    """Size the cage and ray reach of a bake from high-poly sources; returns what it set.

    ``gap`` is measure_projection's answer. Only distances nobody chose are touched: with the
    two not yet separated, or still the pair ``mine`` that an earlier call here returned for
    another choice of sources. The cage stops at the customary share of the model's size:
    beyond it rays start past neighbouring walls more often than they find detail.
    """
    settings = ts.bake
    if not settings.selected_to_active or any(name in given for name in PROJECTION):
        return {}
    size = span(ts)
    if mine is not None:
        if not all(
            math.isclose(getattr(settings, name), value, rel_tol=1e-6)
            for name, value in zip(("cage_extrusion", "ray_distance"), mine)
        ):
            return {}
    elif settings.separate_cage_distance:
        return {}
    else:
        for name in ("ray_distance", "cage_extrusion"):
            prop = settings.bl_rna.properties[name]
            fitted = min(max(prop.default * size / DESIGN_SPAN, prop.hard_min), prop.hard_max)
            if not any(
                math.isclose(getattr(settings, name), value, rel_tol=1e-3)
                for value in (prop.default, fitted)
            ):
                return {}
    front, rear = PROJECT_FRONT * size, PROJECT_REAR * size
    if gap is not None:
        spare = PROJECT_SPARE * size
        front = min(front, gap["outside"] * PROJECT_MARGIN + spare)
        rear = min(rear, gap["inside"] * PROJECT_MARGIN + spare)
    settings.separate_cage_distance = True
    settings.cage_extrusion = front
    settings.ray_distance = front + rear
    return dict(
        cage_extrusion=round(settings.cage_extrusion, 6),
        ray_distance=round(settings.ray_distance, 6),
    )


def fit_bake(ts, given=()):
    """Size the bake reaches nobody has chosen to this model; returns the ones that changed.

    A curvature map baked with an edge 25 mm wide calls every face of a hand-sized prop an
    edge, and the wear that reads it then covers whole parts instead of their rims. A reach
    named in ``given``, or already moved from its factory value, is somebody's choice and stays.
    """
    scale, changed = 1 / fit(ts), {}
    for name in BAKE_REACHES:
        prop = ts.bake.bl_rna.properties[name]
        if name in given or not math.isclose(getattr(ts.bake, name), prop.default, rel_tol=1e-6):
            continue
        value = min(max(prop.default * scale, prop.hard_min), prop.hard_max)
        if not math.isclose(value, prop.default, rel_tol=1e-3):
            setattr(ts.bake, name, value)
            changed[name] = round(value, 6)
    return changed


def declared_size(ts):
    """How large the model really is, once someone has said so and how they know."""
    from ..authoring.physical_space import capture

    size = capture(ts)
    if size["status"] != "KNOWN":
        return {}
    metres = float(f"{size['meters_per_world_unit']:.7g}")  # stored in single precision
    return dict(real_size=dict(metres_per_unit=metres, source=size["provenance"]))


def set_summary(ts, current=False):
    return dict(
        id=ts.id,
        name=ts.name,
        resolution=int(ts.resolution),
        evaluation=ts.preview_backend,
        editing=current,
        meshes=[
            dict(object=ref.object.name, slot=ref.slot_index)
            for ref in ts.assignments
            if ref.object
        ],
        baked_maps={entry.kind: int(entry.image.size[0]) for entry in ts.baked_maps if entry.image},
        layers=len(ts.layers),
        **declared_size(ts),
        tags=sorted(
            {
                item.name[len(PREFIX) :]
                for ref in ts.assignments
                if ref.object
                for item in ref.object.data.attributes
                if item.name.startswith(PREFIX)
            }
        ),
    )


def inspect_scene(session, context, args):
    scene = session.require_scene(context)
    layout = Layout(context.view_layer)
    every = meshes(scene)
    groups = {}  # collection name -> [meshes, how many of them the scene hides]
    for obj in every:
        counts = groups.setdefault(layout.collection(obj), [0, 0])
        counts[0] += 1
        counts[1] += layout.hidden(obj)
    wanted = args.get("collection")
    if wanted is not None:
        if wanted not in groups:
            raise ToolError(f"No collection named {wanted} holds a mesh in this scene")
        chosen = [obj for obj in every if layout.collection(obj) == wanted]
    elif args["hidden"]:
        chosen = every
    else:
        chosen = [obj for obj in every if not layout.hidden(obj)]
    found = []
    for obj in chosen[args["offset"] : args["offset"] + args["limit"]]:
        # A mesh the scene hides may never have been given a world matrix: see Layout.world.
        matrix = layout.world(obj)
        corners = np.asarray([matrix @ _vector(c) for c in obj.bound_box], np.float64)
        low, high = corners.min(axis=0), corners.max(axis=0)
        entry = dict(
            name=obj.name,
            faces=len(obj.data.polygons),
            uv_maps=[uv.name for uv in obj.data.uv_layers],
            slots=[slot.material.name if slot.material else None for slot in obj.material_slots],
            center=rounded((low + high) / 2, decimals(float((high - low).max()))),
            size=rounded(high - low, decimals(float((high - low).max()))),
        )
        if layout.collection(obj):
            entry["collection"] = layout.collection(obj)
        if layout.hidden(obj):
            entry["hidden"] = True
        if obj.data.users > 1:
            entry["shared_mesh"] = True
        found.append(entry)
    result = dict(units=dict(metres_per_unit=unit(context), up="+Z"), objects=found)
    listed = args["offset"] + len(found)
    if listed < len(chosen):
        result["more"] = dict(offset=listed, remaining=len(chosen) - listed)
    named = [
        dict(
            name=name,
            meshes=count,
            **(
                dict(hidden=True)
                if hidden == count
                else dict(hidden_meshes=hidden)
                if hidden
                else {}
            ),
        )
        for name, (count, hidden) in groups.items()
        if name is not None
    ]
    if named:
        result["collections"] = named
    unlisted = len(every) - len(chosen) if wanted is None else 0
    if unlisted:
        result["note"] = (
            f"{unlisted} meshes that the artist's scene hides are not listed: as a rule other "
            "levels of detail, the high-poly model or collision hulls of the same asset. Pass a "
            "collection, or hidden true, to list them. A hidden high-poly model can still be "
            "what bake_maps bakes from (sources)."
        )
    result["texture_sets"] = [
        set_summary(ts, ts.id == session.current) for ts in scene.open_painter.texture_sets
    ]
    return result


def _vector(values):
    from mathutils import Vector

    return Vector(values)


def uv_area(objects):
    """The share of the 0-1 UV square that the meshes' triangles cover (an overlap counts twice)."""
    total = 0.0
    for obj in objects:
        mesh = obj.data
        mesh.calc_loop_triangles()
        corners = np.empty(len(mesh.loop_triangles) * 3, np.int32)
        mesh.loop_triangles.foreach_get("loops", corners)
        uv = np.empty(len(mesh.loops) * 2, np.float32)
        mesh.uv_layers.active.data.foreach_get("uv", uv)
        a, b, c = np.moveaxis(uv.reshape(-1, 2)[corners.reshape(-1, 3)].astype(np.float64), 1, 0)
        doubled = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (
            c[:, 0] - a[:, 0]
        )
        total += float(np.abs(doubled).sum()) / 2
    return total


def edit_together(context, objects, group, work):
    """Run ``work`` with every mesh of ``group`` in Edit Mode and all of it selected.

    One operator then lays them all out together. ``objects`` are the meshes of the whole job:
    the ones outside the group are deselected.
    """
    for obj in objects:
        obj.select_set(obj in group)
    context.view_layer.objects.active = group[0]
    with context.temp_override(
        active_object=group[0],
        object=group[0],
        selected_objects=group,
        selected_editable_objects=group,
    ):
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            if any(obj.mode != "EDIT" for obj in group):
                # Hidden or locked against selection: it would keep the layout it has.
                raise RuntimeError("a mesh did not enter Edit Mode")
            bpy.ops.mesh.select_all(action="SELECT")
            work()
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")


def pack_islands(margin, boxes):
    """Bring the islands in Edit Mode to one texel density and pack them into the UV square."""
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.average_islands_scale()
    bpy.ops.uv.pack_islands(
        rotate=True,
        margin_method="FRACTION",
        margin=margin,
        shape_method="AABB" if boxes else "CONCAVE",
    )


def own_faces(ts, obj):
    """Which faces of the mesh the set textures: those in the material slots assigned to it.

    A mesh with a body, a glass and a light slot is often textured through one of them. The
    other faces keep the artist's materials: they are not parts of the set and take no tag.
    """
    slots = [ref.slot_index for ref in ts.assignments if ref.object == obj]
    used = np.empty(len(obj.data.polygons), np.int32)
    obj.data.polygons.foreach_get("material_index", used)
    return np.isin(used, slots)


def render_uv(mesh):
    """The UV map a mesh renders with: the one a texture set reads."""
    return next((layer for layer in mesh.uv_layers if layer.active_render), mesh.uv_layers.active)


def seamed(obj):
    """The artist marked seams on this mesh: where they want it cut."""
    seams = np.zeros(len(obj.data.edges), bool)
    obj.data.edges.foreach_get("use_seam", seams)
    return bool(seams.any())


@contextmanager
def scene_shaped(objects):
    """Hold meshes in the shape the scene shows them in, while they are laid out.

    Blender's unwrap and island tools measure a mesh in its own coordinates. A board that is
    a cube scaled as an object would get the cube's layout: every face a square, and as much
    texture as a part many times its size. Inside this block the vertices carry the object's
    scale, and after it they have their own values again. A mesh with shape keys is left as
    it is: its keys hold its shape.
    """
    held = []
    try:
        for obj in objects:
            mesh = obj.data
            matrix = np.asarray(obj.matrix_world, np.float64)[:3, :3]
            metric = matrix.T @ matrix
            lengths, axes = np.linalg.eigh(metric)
            if (
                mesh.shape_keys is not None
                or lengths.min() < 1e-12
                or np.allclose(metric, np.eye(3), atol=1e-4)
            ):
                continue
            # The scale without the turn: lengths as the scene has them, faces as they face.
            shape = (axes * np.sqrt(lengths)) @ axes.T
            own = np.empty(len(mesh.vertices) * 3, np.float32)
            mesh.vertices.foreach_get("co", own)
            held.append((mesh, own))
            scaled = own.reshape(-1, 3).astype(np.float64) @ shape
            mesh.vertices.foreach_set("co", scaled.astype(np.float32).ravel())
            mesh.update()
        yield
    finally:
        for mesh, own in held:
            mesh.vertices.foreach_set("co", own)
            mesh.update()


def laid_out_stretch(mesh):
    """The worst stretch of the mesh's active UV map over its coordinates, or None when the
    layout follows the surface (geometry.uv_stretch)."""
    from ..geometry.uv_stretch import stretched

    mesh.calc_loop_triangles()
    count = len(mesh.loop_triangles)
    corners, points = np.empty(count * 3, np.int32), np.empty(count * 3, np.int32)
    mesh.loop_triangles.foreach_get("loops", corners)
    mesh.loop_triangles.foreach_get("vertices", points)
    places = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", places)
    uv = np.empty(len(mesh.loops) * 2, np.float32)
    mesh.uv_layers.active.data.foreach_get("uv", uv)
    return stretched(
        places.reshape(-1, 3)[points.reshape(-1, 3)], uv.reshape(-1, 2)[corners.reshape(-1, 3)]
    )


SEAMS, ANGLE = "seams", "face angle"
STIFF = "face angle: its seams left it stretched"


def lay_out(context, objects, anew):
    """Give the active UV maps of ``objects`` one layout that they share.

    The meshes of ``anew`` are cut and flattened first: along the seams the artist marked, or
    by face angle on a mesh without any, and on one that its seams leave stretched. The others
    keep their islands. All islands then get one texel density, in the scale the scene shows
    the objects at, and are packed with the widest margin that still uses the texture well.
    Returns how each mesh of ``anew`` was cut.
    """
    fresh = set(anew)
    cut = [obj for obj in anew if seamed(obj)]
    flat = [obj for obj in anew if obj not in cut]
    kept = [obj for obj in objects if obj not in fresh]
    how = {obj.name: SEAMS if obj in cut else ANGLE for obj in anew}
    dense = sum(len(obj.data.polygons) for obj in objects) > OUTLINED_FACES

    def edit(group, work):
        edit_together(context, objects, group, work)

    with scene_shaped(objects):
        for index, margin in enumerate(ISLAND_MARGINS):
            if index == 0:
                if cut:
                    edit(cut, lambda: bpy.ops.uv.unwrap(method="ANGLE_BASED", margin=margin))
                    stiff = [obj for obj in cut if laid_out_stretch(obj.data) is not None]
                    cut = [obj for obj in cut if obj not in stiff]
                    flat += stiff
                    how.update({obj.name: STIFF for obj in stiff})
                if flat:
                    # Faces within 66 degrees of one direction share a patch: none is given
                    # more than 2.46 times the texture one way (uv_stretch.STRETCHED is above).
                    edit(
                        flat,
                        lambda: bpy.ops.uv.smart_project(
                            angle_limit=math.radians(66), island_margin=margin, area_weight=0.0
                        ),
                    )
            if index or cut or kept:
                edit(objects, lambda: pack_islands(margin, True))
                # Packed by their outlines, irregular islands lie closer. It can take Blender
                # minutes, so it is left out where the boxes already lie close, and where it
                # gains nothing: with flat patches.
                if not flat and not (kept and dense) and uv_area(objects) < SNUG:
                    edit(objects, lambda: pack_islands(margin, False))
            if uv_area(objects) >= WELL_PACKED:
                break
    return how


def layout_plan(context, ts, anew=False):
    """The meshes ``pack_together`` would lay out, whether each renders with a map of the add-on's
    already, and which it would cut again. Raises when the layout cannot be made."""
    objects = list(dict.fromkeys(ref.object for ref in ts.assignments if ref.object))
    if not objects:
        raise ToolError("This texture set has no meshes to lay out")
    if context.mode != "OBJECT":
        raise ToolError(
            "Blender is not in Object Mode, so nothing can be laid out now. Ask the artist to "
            "leave Edit Mode (Tab), then call this again."
        )
    if len(ts.layers):
        raise ToolError(
            f"This set has {len(ts.layers)} layers, and painted or projected ones follow the "
            "present layout. Lay the meshes out before the first layer: remove the layers "
            "(edit_stack remove), lay them out, then build the stack again."
        )
    for other in ts.id_data.open_painter.texture_sets:
        shared = next((r.object for r in other.assignments if r.object in objects), None)
        if other.id != ts.id and shared is not None:
            raise ToolError(
                f"{shared.name} is also textured by {other.name} through another material slot. "
                "A mesh renders with one UV map, so a new layout would move that set's too."
            )
    # A mesh that already renders with a map of the add-on's is laid out again in that one.
    ours = {obj: render_uv(obj.data).name.startswith(PACKED) for obj in objects}
    for obj in objects:
        if not own_faces(ts, obj).all():
            raise ToolError(
                f"{obj.name} has faces in material slots that this set does not texture, and a "
                "new layout would move their UVs too. Make the set from all of its slots, or "
                "ask the artist to lay the mesh out."
            )
        if not ours[obj] and len(obj.data.uv_layers) >= UV_MAPS:
            raise ToolError(
                f"{obj.name} already has {UV_MAPS} UV maps, the most Blender keeps on a mesh. "
                "Ask the artist to remove one, then call this again."
            )
        if not obj.visible_get():
            raise ToolError(
                f"{obj.name} is hidden in the artist's scene, so its UVs cannot be laid out. "
                "Ask the artist to show it, then call this again."
            )
    again = []
    if anew:
        from ..geometry import texel_density

        again = [obj for obj, _ in texel_density.stretch(ts) if obj in ours]
        if not again:
            raise ToolError(
                "No mesh of this set has stretched UVs, so there is nothing to cut again. "
                "pack: true lays the islands the meshes have out together."
            )
    elif all(ours.values()):
        raise ToolError(
            f"These meshes already share one layout: the UV map {PACKED} of an earlier pack."
        )
    return objects, ours, again


def pack_together(context, ts, plan):
    """One layout for a set whose meshes were laid out one by one, or badly.

    Every mesh gets a copy of the UV map it renders with. The copies are brought to one texel
    density and packed together, and each becomes the map its mesh renders with: the one the
    set reads, bakes and exports through. The meshes' own UV maps stay as they were. The meshes
    ``plan`` (``layout_plan``) names to cut are cut and flattened again in their copy.
    Returns the meshes, and how each one that was cut again was cut.
    """
    objects, ours, again = plan
    layers = context.view_layer.objects
    active, selected = layers.active, [item for item in layers if item.select_get()]
    before = {obj: (obj.data.uv_layers.active.name, render_uv(obj.data).name) for obj in objects}
    made, was = {}, {}

    def put_back():
        for obj, name in made.items():
            layer = obj.data.uv_layers.get(name)
            if layer is not None:
                obj.data.uv_layers.remove(layer)
        for obj, values in was.items():
            obj.data.uv_layers[before[obj][1]].data.foreach_set("uv", values)
        for obj, (edited, rendered) in before.items():
            maps = obj.data.uv_layers
            maps.active = maps[edited]
            maps[rendered].active_render = True

    try:
        for obj in objects:
            maps = obj.data.uv_layers
            maps.active = maps[before[obj][1]]  # a new map starts as a copy of the active one
            if ours[obj]:
                was[obj] = np.empty(len(obj.data.loops) * 2, np.float32)
                maps.active.data.foreach_get("uv", was[obj])
                continue
            made[obj] = maps.new(name=PACKED, do_init=True).name
            maps.active = maps[made[obj]]
            maps[made[obj]].active_render = True
        for item in selected:
            item.select_set(False)
        how = lay_out(context, objects, again)
    except RuntimeError:
        put_back()
        raise ToolError(
            "These meshes could not be laid out here. Ask the artist to show them in the "
            "viewport and unlock their selection, then call this again."
        ) from None
    except Exception:
        put_back()
        raise
    finally:
        for obj in objects:
            obj.select_set(False)
        for item in selected:
            item.select_set(True)
        layers.active = active
    return objects, how


def unwrap(context, objects):
    """First UV maps for meshes that have none, in one layout that they share (lay_out)."""
    layers = context.view_layer.objects
    active, selected = layers.active, [item for item in layers if item.select_get()]
    names = {obj.name: obj.data.uv_layers.new(name="UVMap").name for obj in objects}
    try:
        for item in selected:
            item.select_set(False)
        return lay_out(context, objects, objects)
    except RuntimeError:
        for obj in objects:
            made = obj.data.uv_layers.get(names[obj.name])
            if made is not None:
                obj.data.uv_layers.remove(made)
        raise ToolError(
            "These meshes could not be unwrapped here. Ask the artist to show them in the "
            "viewport and unlock their selection, or to unwrap them themselves."
        ) from None
    finally:
        for obj in objects:
            obj.select_set(False)
        for item in selected:
            item.select_set(True)
        layers.active = active


def texels_per_metre(ts, context):
    """Texels along a metre of surface at the set's resolution, or None without mapped faces.

    The same figure as health reports, from the set's remembered density: cheap enough to
    state whenever the set is read.
    """
    from ..evaluation import physical

    tile = physical.density(ts)
    return None if tile is None else round(int(ts.resolution) / tile / max(unit(context), 1e-12))


# Texels per metre beyond what a first-person asset is given: such a set needs no more.
GENEROUS = 2048


def health(ts, context, advise=True):
    """What an art lead checks before any paint goes on: texel density and the UV layout.

    A finding names the call that mends it, unless ``advise`` is off: the answer of that very
    call says what is left, and calling it again would change nothing.
    """
    from ..baking import diagnostics, doctor
    from ..geometry import texel_density

    result = {}
    try:
        found = texel_density.measure(ts)
        metres = max(unit(context), 1e-12)
        per_metre = found["texels_per_world_unit"] / metres
        size = int(ts.resolution)
        result["texel_density"] = dict(
            texels_per_metre=round(per_metre),
            at_4096=round(per_metre * 4096 / size),
            uv_space_used=round(found["sampled_occupancy"], 3),
            note="Texels per metre of surface at this set's resolution and at 4096. At the "
            "export size most game assets want about 512, first-person and hero assets about "
            "1024, and something held up to the camera several thousand.",
        )
        longest = span(ts) * metres
        result["model_size_m"] = round(longest, 4)
        across = per_metre * longest
        if across < 1024 and per_metre >= GENEROUS:
            # A small prop: dense enough to ship, and still few texels from end to end.
            result["texel_density"]["advice"] = (
                f"At {size} px the model is about {round(across)} texels across: a render it "
                f"fills looks blocky, though {round(per_metre)} texels per metre is more than "
                f"most games give a prop. Judge it in renders that span {round(960 / per_metre, 2)} m "
                "or more (one texel a pixel at 960 px), and raise the resolution only for a hero "
                "object seen closer than that."
            )
        elif across < 1024:
            # A frame filled by the model shows about one texel per pixel only above this.
            sizes = [side for side in (2048, 4096) if side > size and across * side / size >= 800]
            several = len({ref.object for ref in ts.assignments if ref.object}) > 1
            result["texel_density"]["advice"] = (
                f"At {size} px the model is only about {round(across)} texels across, so close "
                "renders look blocky and fine grain breaks up. "
                + (
                    f"Block in at {size}, then judge detail at {sizes[0]}: configure_texture_set "
                    f"resolution {sizes[0]} and bake again at that size."
                    if sizes
                    else "Work at the largest size the computer handles and give groups of parts "
                    "texture sets of their own: each set gets the full texture."
                )
                # A size that large is slow to work at: several smaller sets hold as much.
                + (
                    " Or give groups of parts texture sets of their own: each set gets the full "
                    "texture, at a smaller size."
                    if several and sizes and sizes[0] > 2048
                    else ""
                )
            )
        if found["outside_triangles"]:
            result["uv_warnings"] = [
                f"{found['outside_triangles']} triangles lie outside the 0-1 UV square and get "
                "no texture of their own"
            ]
    except Exception as error:  # a measure must never stop the setup it reports on
        # The add-on's own sentence says why. Any other failure's text stays in Blender.
        why = f": {message(error)}" if isinstance(error, ValueError) else ""
        result["texel_density"] = dict(note="not measured" + why)
    try:
        findings = doctor.check_uvs(ts)
    except Exception:
        findings = []
    # Meshes that were each laid out on their own overlap one another: every one of them says
    # so, naming all the others. That is one finding with one remedy.
    apart = sorted(
        item.object_name
        for item in findings
        if item.severity == "WARNING" and diagnostics.ALSO_OVERLAPS in item.message
    )
    problems = [
        (f"{item.object_name}: " if item.object_name else "")
        + item.message.removesuffix(doctor.UNSELECTABLE)
        for item in findings
        if item.severity in {"ERROR", "WARNING"} and item.object_name not in apart
    ]
    try:
        uneven = texel_density.stretch(ts)
    except Exception:
        uneven = []

    def listed(names):
        return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")

    if apart:
        problems.insert(
            0,
            f"{len(apart)} meshes overlap one another in UV space ({listed(apart)}): each was "
            "laid out on its own, so they would share texels and their bakes would bleed into "
            "one another."
            + (
                ""
                if not advise
                else " The same call lays them out together."
                if uneven
                else " configure_texture_set {pack: true} lays them out together in a new UV "
                "map, before any bake or layer."
            ),
        )
        result["uv_overlap"] = len(apart)
    copies = [item for item in findings if item.message.startswith(diagnostics.STACKED)]
    if copies:
        several = len({item.object_name for item in copies}) > 1
        result["uv_shared"] = (
            f"{listed(sorted({item.object_name for item in copies}))}: "
            + ("some of their faces lie" if several else "some of its faces lie")
            + " exactly on others in UV space, so one texture serves every copy. That is usually "
            "meant: keep it. A decal or stroke on one copy shows on all of them"
            + (
                ", and lettering reads backwards on a mirrored one."
                if any(diagnostics.MIRRORED in item.message for item in copies)
                else "."
            )
            + (
                " Only parts that must look different need texels of their own: "
                "configure_texture_set {pack: true}."
                if advise and several
                else ""
            )
        )
    if uneven:
        worst = max(ratio for _, ratio in uneven)
        several = len(uneven) > 1
        problems.insert(
            0,
            f"{len(uneven)} mesh{'es have' if several else ' has'} stretched UVs "
            f"({listed([obj.name for obj, _ in uneven])}): a face gets "
            f"{'more than 100' if worst >= 100 else format(worst, '.2g')} times more texture "
            "one way than the other, so detail smears along it and the texture is spent "
            "unevenly."
            + (
                " configure_texture_set {unwrap: true} cuts and flattens "
                f"{'them' if several else 'it'} again in a new UV map, before any bake or layer."
                if advise
                else f" {'They' if several else 'It'} could not be laid out better here: tell "
                "the artist."
            ),
        )
        result["uv_stretch"] = len(uneven)
    if problems:
        result.setdefault("uv_warnings", []).extend(problems[:12])
    return result


def create_texture_set(session, context, args):
    from ..core import texture_set_manager as sets

    scene = session.require_scene(context)
    chosen, bare = [], []
    for item in args["objects"]:
        obj = scene.objects.get(item["name"])
        if obj is None or obj.type != "MESH":
            raise ToolError(f"No mesh named {item['name']} in this scene")
        if not obj.data.polygons:
            raise ToolError(f"{obj.name} has no faces to texture")
        if obj.data.users > 1:
            raise ToolError(
                f"{obj.name} shares its mesh with another object, so its parts and UVs cannot be "
                "set up on their own. Ask the artist to make it single-user in Blender (Object > "
                "Relations > Make Single User > Object & Data), then call this again."
            )
        if not obj.data.uv_layers:
            if not args["unwrap"]:
                raise ToolError(
                    f"{obj.name} has no UV map. Call create_texture_set again with unwrap true to "
                    "give it an automatic one, or ask the artist to unwrap it."
                )
            bare.append(obj)
        if obj.material_slots and item["slot"] >= len(obj.material_slots):
            raise ToolError(f"{obj.name} has no material slot {item['slot']}")
        for other in scene.open_painter.texture_sets:
            if any(r.object == obj and r.slot_index == item["slot"] for r in other.assignments):
                raise ToolError(f"{obj.name} slot {item['slot']} already belongs to {other.name}")
        chosen.append((obj, item["slot"]))
    if len(set(chosen)) != len(chosen):
        raise ToolError("Each object and slot can be listed once")
    bare = list(dict.fromkeys(bare))
    mapped = [obj.name for obj, _ in chosen if obj not in bare]
    if bare and mapped:
        raise ToolError(
            f"{', '.join(mapped[:4])} already have UV maps and {', '.join(o.name for o in bare[:4])} "
            "have none: automatic maps for these would overlap the others. Give the meshes "
            "without UVs a texture set of their own."
        )
    if bare and context.mode != "OBJECT":
        raise ToolError(
            "Blender is not in Object Mode, so nothing can be unwrapped now. Ask the artist to "
            "leave Edit Mode (Tab), then call this again."
        )
    layout = Layout(context.view_layer)
    listed = list(dict.fromkeys(obj for obj, _ in chosen))
    # Blender evaluates nothing it does not show: a mesh in a hidden collection has no current
    # shape or place to bake, measure or paint. The eye icon alone hides it from an unwrap.
    asleep = [obj for obj in listed if not layout.evaluated(obj)]
    unseen = [obj for obj in bare if obj not in asleep and not obj.visible_get()]
    if (asleep or unseen) and not args["show"]:
        first = (asleep or unseen)[0]
        held = layout.collection(first)
        raise ToolError(
            f"{first.name} is hidden in the artist's scene"
            + (f" (collection {held})" if held else "")
            + ", so it cannot be "
            + ("textured" if asleep else "unwrapped")
            + " as it is. Call create_texture_set again with show true to show it there, or "
            "choose meshes the scene shows."
        )
    shown, restore = layout.show(listed) if args["show"] else ([], lambda: None)
    identifier = None
    try:
        unwrapped = unwrap(context, bare) if bare else {}
        ts = sets.create(scene, args["name"], int(args["resolution"]))
        identifier = ts.id
        for obj, slot in chosen:
            sets.assign(scene, ts, obj, slot)
    except Exception:
        if identifier is not None:
            index = next(
                i for i, t in enumerate(scene.open_painter.texture_sets) if t.id == identifier
            )
            sets.remove(scene, index)
        for obj in bare:  # they had no UV map before this call
            while obj.data.uv_layers:
                obj.data.uv_layers.remove(obj.data.uv_layers[0])
        restore()
        raise
    session.own(ts)
    # Relief depth is a scene length. A set starts with the depth that suits a model two units
    # across: on a hand-sized model that would be boulders. The bake reaches are lengths too.
    ts.height_distance = RELIEF / fit(ts)
    fit_bake(ts)
    # An automatic layout that is still stretched would come out the same again.
    result = dict(
        status="Created", texture_set=set_summary(ts, True), **health(ts, context, not unwrapped)
    )
    stretched, overlapping = result.pop("uv_stretch", 0), result.pop("uv_overlap", 0)
    if unwrapped:
        result["unwrapped"] = unwrapped
        result["note"] = (
            "These meshes had no UV map and got an automatic one. Tell the artist: it is fine "
            "for a look, and hand-made UVs pack better for a shipped asset."
        )
    from . import model_maps

    brought = model_maps.listed(ts)
    if brought:
        result["model_maps"] = brought
        relief = any("NORMAL" in images for images in brought.values())
        result["model_maps_note"] = (
            "Images the meshes' own material shows, which the set has taken the place of. "
            + (
                "NORMAL holds relief that is not in the mesh, and the model looks smooth without "
                "it: after bake_maps, edit_stack {op: add_model_maps, id: new:own} keeps it under "
                "every material. "
                if relief
                else ""
            )
            + "To go on from the artist's own look, pass maps [BASE_COLOR, ROUGHNESS, METALLIC, "
            "NORMAL] there. Packing or unwrapping the set makes all of them useless."
        )
    if shown:
        result["shown"] = shown
        result["shown_note"] = (
            "These collections were hidden in the artist's scene and are shown now, with "
            "everything in them. Tell the artist. If another version of the model sits in the "
            "same place, leave it out of pictures with render_view hide."
        )
    result["next"] = (
        ""
        if unwrapped
        else "configure_texture_set {unwrap: true} first: the UVs of these meshes are stretched. Then "
        if stretched
        else "configure_texture_set {pack: true} first: these meshes do not share one UV layout. Then "
        if overlapping
        else ""
    ) + "list_parts and tag_parts to name what each part is, then bake_maps."
    return result


def configure_texture_set(session, context, args):
    if ("metres_per_unit" in args) != ("size_source" in args):
        raise ToolError(
            "Give metres_per_unit and size_source together: the size, and how you know it"
        )
    project = session.require_scene(context).open_painter
    if "texture_set" in args:
        ts = next((t for t in project.texture_sets if args["texture_set"] in (t.id, t.name)), None)
        if ts is None:
            raise ToolError("No such texture set")
        if ts.id not in session.sets:
            raise ToolError("This session may edit its own sets and the set chosen when pairing")
        session.current = ts.id
    ts = session.target(context)
    # Every refusal comes before the first change, and the layout, which can still fail, first.
    if "size_source" in args and not args["size_source"].strip():
        raise ToolError("size_source: say how you know the size")
    anew = bool(args.get("unwrap"))
    plan = layout_plan(context, ts, anew) if anew or args.get("pack") else None
    objects, how = pack_together(context, ts, plan) if plan else ((), {})
    note = None
    if (
        "evaluation" not in args
        and ts.preview_backend == "LIVE"
        and int(args.get("resolution", 0)) >= HEAVY_SIDE
        and int(args["resolution"]) > int(ts.resolution)
        and len(ts.layers) > HEAVY_LAYERS
    ):
        # The live evaluator keeps every layer's result on the GPU: gigabytes at this size.
        args = dict(args, evaluation="CPU")
        note = (
            f"This set now uses the CPU evaluator: at {args['resolution']} the live one needs "
            f"several gigabytes for {len(ts.layers)} layers. Renders take longer and are exact. "
            "Pass evaluation LIVE with the resolution to choose it anyway."
        )
    # The live evaluator builds the whole stack as soon as it is chosen or resized, gigabytes for
    # a deep one, so it is left before the size changes and taken up after.
    evaluation = args.get("evaluation", ts.preview_backend)
    if evaluation == "CPU" and ts.preview_backend != "CPU":
        ts.preview_backend = "CPU"
    if "resolution" in args and ts.resolution != args["resolution"]:
        ts.resolution = args["resolution"]
    if ts.preview_backend != evaluation:
        ts.preview_backend = evaluation
    if "metres_per_unit" in args:
        from ..authoring import physical_space

        physical_space.declare(ts, args["metres_per_unit"], args["size_source"].strip())
    if plan is None:
        result = dict(status="Ready", texture_set=set_summary(ts, True))
        if note:
            result["note"] = note
        return result
    report = health(ts, context, advise=not anew)
    report.pop("uv_overlap", None)
    report.pop("uv_stretch", None)
    result = dict(
        status="Unwrapped" if anew else "Packed",
        texture_set=set_summary(ts, True),
        uv_map=PACKED,
        meshes=len(objects),
        **report,
    )
    if anew:
        result["unwrapped"] = how
        result["note"] = (
            "The meshes named in unwrapped had stretched UVs and were cut and flattened again. "
            f"All meshes of the set now render with a new UV map, {PACKED}, in one layout at "
            "one texel density. Their own UV maps are still in the file. Tell the artist: the "
            "automatic cuts are fine for a look, and hand-made UVs pack better for a shipped "
            "asset."
        )
    else:
        result["note"] = (
            f"These meshes now render with a new UV map, {PACKED}, in which their islands "
            "share one layout at one texel density. Their own UV maps are still in the file. "
            "Tell the artist."
        )
    if note:
        result["note"] += f" {note}"
    stale = sorted(entry.kind for entry in ts.baked_maps if entry.image)
    if stale:
        result["bake_again"] = stale
        result["note"] += " The baked maps were made for the old layout: bake each one again."
    return result


# ---- parts ----------------------------------------------------------------------------


def face_table(obj):
    """World centers, normals and areas of an object's faces, and its corner vertex indices."""
    mesh = obj.data
    count = len(mesh.polygons)
    matrix = np.asarray(obj.matrix_world, np.float64)
    centers, normals = np.empty((count, 3), np.float32), np.empty((count, 3), np.float32)
    areas = np.empty(count, np.float32)
    mesh.polygons.foreach_get("center", centers.ravel())
    mesh.polygons.foreach_get("normal", normals.ravel())
    mesh.polygons.foreach_get("area", areas)
    normals = normals @ np.linalg.inv(matrix[:3, :3])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    return centers @ matrix[:3, :3].T + matrix[:3, 3], normals, areas


def list_parts(session, context, args):
    ts = session.target(context)
    places = decimals(span(ts))
    objects = list(dict.fromkeys(ref.object for ref in ts.assignments if ref.object))
    if "object" in args:
        objects = [obj for obj in objects if obj.name == args["object"]]
        if not objects:
            raise ToolError(f"{args['object']} is not assigned to this texture set")
    islands = args.get("islands", False)
    rows = []
    for obj in objects:
        mesh = obj.data
        shell = pieces.shells(mesh)
        if not len(shell):
            continue
        part = layout_islands(obj) if islands else shell
        inside = shell[np.unique(part, return_index=True)[1]]  # the part an island is cut from
        points = world_vertices(obj)
        totals = np.empty(len(mesh.polygons), np.int32)
        mesh.polygons.foreach_get("loop_total", totals)
        corners = np.empty(len(mesh.loops), np.int32)
        mesh.loops.foreach_get("vertex_index", corners)
        # A shell is listed by the faces the set textures: one that lies wholly in another
        # material slot is not a part of this set. The numbers stay those of the mesh.
        mine = own_faces(ts, obj)
        held = np.repeat(mine, totals)
        owner = np.repeat(part, totals)[held]
        count = int(part.max()) + 1
        low, high = np.full((count, 3), np.inf), np.full((count, 3), -np.inf)
        np.minimum.at(low, owner, points[corners[held]])
        np.maximum.at(high, owner, points[corners[held]])
        faces = np.bincount(part[mine], minlength=count)
        for index in range(count):
            size = high[index] - low[index]
            if faces[index] and size.max() >= args.get("min_size", 0):
                rows.append(
                    [obj.name, index, *([int(inside[index])] if islands else []), int(faces[index])]
                    + rounded((low[index] + high[index]) / 2, places)
                    + rounded(size, places)
                )
    page = rows[args["offset"] : args["offset"] + args["limit"]]
    end = args["offset"] + len(page)
    return dict(
        columns=["object", *(["island"] if islands else []), "part"]
        + ["faces", "x", "y", "z", "size_x", "size_y", "size_z"],
        **{"islands" if islands else "parts": page},
        total=len(rows),
        **(dict(next_offset=end) if end < len(rows) else {}),
    )


def layout_islands(obj):
    """The UV island of every face, in the UV map the set draws in."""
    return pieces.islands(obj.data, render_uv(obj.data).name)


def numbers(items, group, name, what):
    """The faces whose number in ``group`` is listed: numbers and ranges such as 4-9."""
    count = int(group.max()) + 1 if len(group) else 0
    chosen = np.zeros(count, bool)
    for item in items:
        first, _, last = item.partition("-")
        if not first.isdigit() or (last and not last.isdigit()):
            raise ToolError(f"{what}: use numbers or ranges such as 4-9, not {item}")
        low, high = int(first), int(last or first)
        if low > high or high >= count:
            raise ToolError(f"{name} has {what} 0 to {count - 1}, not {item}")
        chosen[low : high + 1] = True
    return chosen[group]


def tag_parts(session, context, args):
    ts = session.target(context)
    objects = list(dict.fromkeys(ref.object for ref in ts.assignments if ref.object))
    if edited := next((obj.name for obj in objects if obj.mode == "EDIT"), None):
        raise ToolError(
            f"{edited} is in Edit Mode, so its faces cannot be named now. Ask the artist to "
            "leave it (Tab), then call this again."
        )
    by_name = {obj.name: obj for obj in objects}
    shells = {obj.name: pieces.shells(obj.data) for obj in objects}
    islands = {}
    # Faces in a material slot the set does not texture take no tag: nothing is drawn there.
    mine = {obj.name: own_faces(ts, obj) for obj in objects}
    tables = {}
    report = {}
    results = {}
    for tag in args["tags"]:
        if tag["name"] in results:
            raise ToolError(f"{tag['name']} is listed twice")
        chosen = {name: np.zeros(len(shell), bool) for name, shell in shells.items()}
        for rule in tag["rules"]:
            for name in named(rule["object"], by_name):
                hit = np.ones(len(shells[name]), bool)
                if "parts" in rule:
                    hit &= numbers(rule["parts"], shells[name], name, "parts")
                if "islands" in rule:
                    if name not in islands:
                        islands[name] = layout_islands(by_name[name])
                    hit &= numbers(rule["islands"], islands[name], name, "islands")
                if rule.keys() & {"bounds_min", "bounds_max", "facing"}:
                    if name not in tables:
                        tables[name] = face_table(by_name[name])
                    centers, normals, _ = tables[name]
                    if "bounds_min" in rule:
                        hit &= (centers >= rule["bounds_min"]).all(axis=1)
                    if "bounds_max" in rule:
                        hit &= (centers <= rule["bounds_max"]).all(axis=1)
                    if "facing" in rule:
                        axis = np.asarray(rule["facing"], np.float64)
                        if not np.linalg.norm(axis):
                            raise ToolError("facing: give a direction")
                        axis /= np.linalg.norm(axis)
                        hit &= normals @ axis >= np.cos(np.radians(rule["angle"])) - 1e-6
                if rule.get("exclude"):
                    chosen[name] &= ~hit
                else:
                    chosen[name] |= hit & mine[name]
        total = int(sum(mask.sum() for mask in chosen.values()))
        if not total:
            raise ToolError(f"{tag['name']}: no faces match its rules")
        results[tag["name"]] = chosen
        report[tag["name"]] = dict(
            faces=total, objects=[name for name, mask in chosen.items() if mask.any()]
        )
    shaping = shaping_tags(session, ts)
    for tag, chosen in results.items():  # every refusal comes before the first tag is written
        for name, mask in chosen.items():
            now = read_tag(by_name[name], PREFIX + tag)
            layer, fixed = shaping.get(PREFIX + tag, ("", False))
            if layer and (now & ~mask | (mask & ~now if fixed else False)).any():
                raise ToolError(
                    f"The tag {tag} masks {layer}, which the artist painted or locked, and these "
                    f"rules would change where it shows on {name}. Use another tag name for "
                    "your own layers."
                )
    for tag, chosen in results.items():
        for name, mask in chosen.items():
            write_tag(by_name[name], PREFIX + tag, mask)
    from ..core.layer_stack import invalidate

    for obj in objects:
        obj.data.update()
    invalidate(ts)
    return dict(
        status="Tagged",
        tags=report,
        use="Mask with values {source: MESH, mesh: {kind: ATTRIBUTE, attribute: op_tag_<name>}}",
    )


def named(wanted, by_name):
    """The set's objects a rule names: the one of that name, or all whose name fits a pattern.

    A game asset is often dozens of objects named by what they are. With * for any run of
    characters and ? for one, a rule names every knob at once.
    """
    if wanted in by_name:
        return [wanted]
    if not set(wanted) & set("*?"):
        raise ToolError(f"{wanted} is not assigned to this texture set")
    fits = re.compile(
        "".join(
            ".*" if char == "*" else "." if char == "?" else re.escape(char) for char in wanted
        ),
        re.DOTALL,
    ).fullmatch
    found = [name for name in by_name if fits(name)]
    if not found:
        raise ToolError(f"No object of this texture set has a name like {wanted}")
    return found


def shaping_tags(session, ts):
    """The tags that decide where something the artist painted or locked shows:
    {attribute: (the layer it masks, whether that one is locked)}.

    Painting may gain faces, for a tag that missed some, and never lose any.
    """
    from ..authoring import commands, document

    before = document.snapshot(ts)
    found = {}
    for fixed, held in (
        (False, commands.protected(ts, before, session.made)),
        (True, commands.locked(ts, before)),
    ):
        whole = {path[1] for path in held if len(path) == 2}
        inside = whole | set(commands.around(before, whole))
        for layer in before["layers"]:
            for mask in layer["masks"]:
                if (
                    mask["source"] == "MESH"
                    and mask["mesh"]["kind"] == "ATTRIBUTE"
                    and (
                        layer["id"] in inside
                        or ("layers", layer["id"], "masks", mask["id"]) in held
                    )
                ):
                    found[mask["mesh"]["attribute"]] = (layer["name"], fixed)
    return found


def read_tag(obj, name):
    """The faces that carry a tag now."""
    stored = obj.data.attributes.get(name)
    values = np.zeros(len(obj.data.polygons), bool)
    if stored is None:
        return values
    if (stored.domain, stored.data_type) != ("FACE", "BOOLEAN"):
        raise ToolError(f"{obj.name} already has another attribute named {name}")
    stored.data.foreach_get("value", values)
    return values


def write_tag(obj, name, values):
    attributes = obj.data.attributes
    # Every mesh carries the tag, so a mask reads it as empty rather than missing.
    stored = attributes.get(name) or attributes.new(name, "BOOLEAN", "FACE")
    stored.data.foreach_set("value", values)


# ---- mesh maps --------------------------------------------------------------------------


def set_sources(scene, ts, rows):
    """Choose the high-poly meshes NORMAL and AO are projected from; none bakes the set itself."""
    lows = list(dict.fromkeys(ref.object for ref in ts.assignments if ref.object))
    chosen = []
    for index, row in enumerate(rows):
        source = scene.objects.get(row["name"])
        if source is None or source.type != "MESH":
            raise ToolError(f"sources[{index}]: no mesh named {row['name']} in this scene")
        if source in lows:
            raise ToolError(
                f"sources[{index}]: {source.name} belongs to this texture set. A source is "
                "another, more detailed mesh in the same place."
            )
        target = scene.objects.get(row["target"]) if "target" in row else None
        if "target" in row and target not in lows:
            raise ToolError(f"sources[{index}]: {row['target']} is not a mesh of this texture set")
        chosen.append((source, target))
    paired = [target is not None for _, target in chosen]
    if any(paired) and not all(paired):
        raise ToolError("sources: give every source its target, or none of them")
    if all(paired):
        bare = [low.name for low in lows if low not in {target for _, target in chosen}]
        if chosen and bare:
            raise ToolError(
                f"sources: {bare[0]} has no source. Give every mesh of the set one, or leave "
                "every target out to project all sources onto all meshes."
            )
    settings = ts.bake
    settings.high_objects.clear()
    for source, target in chosen:
        ref = settings.high_objects.add()
        ref.object, ref.name = source, source.name
        if target is not None:
            ref.target = target
    settings.active_high = 0
    settings.selected_to_active = bool(chosen)
    settings.source_mode = "MATCHED" if chosen and all(paired) else "ALL"


def bake_choices(session, ts):
    """The set's bake settings as they are now, and what puts them back: a bake that makes no map
    must not leave the artist with other settings than they had."""
    from ..core import layer_stack

    identifier, saved = ts.id, layer_stack.snapshot(ts.bake)
    saved.pop("corrections")  # the artist's painting, which no bake writes to
    chosen, fitted = session.reaches.get(identifier), session.projections.get(identifier)
    chosen = None if chosen is None else set(chosen)

    def put_back(ts):
        ts.bake.high_objects.clear()  # a restore leaves the rows alone when it has none to write
        layer_stack.restore(saved, ts.bake)
        for kept, value in ((session.reaches, chosen), (session.projections, fitted)):
            if value is None:
                kept.pop(identifier, None)
            else:
                kept[identifier] = value

    return put_back


def bake_maps(session, context, args):
    """A job: one step per map. The artist sees it as a bake of their own, and can stop it."""
    from ..authoring import transactions
    from ..baking import history
    from ..baking.jobs import OP_OT_bake_queue as queue

    ts = session.target(context)
    transactions.idle()
    identifier, place, put_back = ts.id, ts.as_pointer(), bake_choices(session, ts)
    named = SimpleNamespace(id=identifier)  # for the history: the set itself may be gone by then
    error, complete, started = "", False, False

    def current():
        """The set, while the artist has neither removed, moved nor undone it under the bake."""
        found = session.found(identifier)
        return found if found is not None and found.as_pointer() == place else None

    def landed():
        return (history.running(named) or {}).get("done", []) if started else []

    queue.running_set_id, queue.stop_requested = identifier, False
    try:
        projected, gap, fitted, projection = bake_setup(session, context, ts, args)
        from ..baking import bake_manager

        started = True
        steps = bake_manager.bake_steps(context, ts)
        for index in range(1, len(args["maps"]) + 2):
            session.require_scene(context)
            if current() is None:
                raise ToolError(
                    "The texture sets changed while Blender was baking, which stopped the bake. "
                    "Read inspect_scene, then bake again."
                )
            if queue.stop_requested:
                break
            kind = next(steps, None)
            if kind is None:
                complete = True
                break
            yield f"Baking {kind.replace('_', ' ').lower()} ({index} of {len(args['maps'])})"
    except Exception as problem:
        error = str(problem)
        raise
    finally:
        queue.running_set_id, queue.stop_requested = "", False
        done = list(landed())
        session.landed += len(done)
        if not done and (ts := current()) is not None:
            put_back(ts)
        if started:
            history.finish(named, error=error, stopped=not complete and not error)
    ts = current()
    if not complete:
        return dict(
            status="Stopped",
            baked=done,
            texture_set=set_summary(ts, True),
            note="The artist stopped the bake in Blender. The maps named in baked are done and "
            "stay. Ask them before you bake again.",
        )
    return bake_report(ts, args, projected, gap, fitted, projection)


def bake_setup(session, context, ts, args):
    """Write what a bake was asked for into the set, with lengths that suit its model.

    Returns the maps projected from high-poly sources, how far these stand from the set's
    meshes, the lengths that were fitted, and those of them that belong to the projection.
    """
    settings = ts.bake
    given = args.get("settings", {})
    assign(settings, given, "settings", {kind.lower() for kind in MAPS})
    if "sources" in args:
        set_sources(session.require_scene(context), ts, args["sources"])
    # A length this session set stays as set, also when it equals the factory value.
    chosen = session.reaches.setdefault(ts.id, set())
    chosen.update(name for name in given if name in (*BAKE_REACHES, *PROJECTION))
    fitted = fit_bake(ts, chosen)
    projected = [kind for kind in ("NORMAL", "AO") if kind in args["maps"]]
    gap = measure_projection(ts) if projected and settings.selected_to_active else None
    projection = (
        fit_projection(ts, gap, chosen, session.projections.get(ts.id)) if projected else {}
    )
    if projection:
        session.projections[ts.id] = (ts.bake.cage_extrusion, ts.bake.ray_distance)
        fitted.update(projection)
    missing = [kind for kind in args["maps"] if not hasattr(settings, kind.lower())]
    if missing:
        raise ToolError(f"This version cannot bake {', '.join(missing)}")
    for kind in MAPS:
        if hasattr(settings, kind.lower()):
            setattr(settings, kind.lower(), kind in args["maps"])
    return projected, gap, fitted, projection


def bake_report(ts, args, projected, gap, fitted, projection):
    """What the assistant reads after a bake: the maps, their lengths and what to do with them."""
    result = dict(status="Baked", texture_set=set_summary(ts, True))
    if "CURVATURE" in args["maps"]:
        # What every edge-wear and chip mask reads: say how wide an edge is, so it can be chosen.
        result["edge_width"] = round(ts.bake.mean_curvature_distance, 6)
    if projected and ts.bake.selected_to_active:
        cage = ts.bake.cage_extrusion if ts.bake.separate_cage_distance else ts.bake.ray_distance
        reach = ts.bake.ray_distance
        result["baked_from"] = dict(
            maps=projected,
            sources=sum(1 for ref in ts.bake.high_objects if ref.object),
            cage=round(cage, 6),
            reach=round(reach, 6),
            note="Projected from the high-poly sources. Rays start cage (settings "
            "cage_extrusion with separate_cage_distance true) outside the game mesh and stop "
            "reach (ray_distance) from there, both in scene units: detail raised higher than "
            "the cage, or cut deeper than reach minus cage, comes out flat or smeared. detail "
            "is how far the sources stand outside and lie inside the game meshes at most, as "
            "a ray travels, and on which mesh. Look at render_view baked NORMAL, and let "
            "run_action bake_doctor count the rays that miss.",
        )
        if gap is not None:
            result["baked_from"]["detail"] = dict(
                outside=round(gap["outside"], 6),
                outside_on=gap["outside_on"],
                inside=round(gap["inside"], 6),
                inside_on=gap["inside_on"],
            )
            lost = []
            if gap["outside"] > cage:
                lost.append(
                    f"the sources stand up to {gap['outside']:.6f} outside {gap['outside_on']}, "
                    f"past the cage ({cage:.6f}): raised detail there is cut off. A larger "
                    "settings cage_extrusion (with ray_distance raised by as much) reaches it, "
                    "and starts rays past walls nearer than that"
                )
            if reach > 0 and gap["inside"] > reach - cage:
                lost.append(
                    f"the sources lie up to {gap['inside']:.6f} inside {gap['inside_on']}, "
                    f"deeper than the rays go ({reach - cage:.6f} below the surface): detail "
                    "cut that deep comes out flat. A larger settings ray_distance reaches it"
                )
            if lost:
                result["baked_from"]["warning"] = "Measured on the meshes, " + "; ".join(lost) + "."
    from .stack_tools import baked_unshown

    waiting = [
        kind
        for kind in baked_unshown(ts)
        if kind in args["maps"] and (kind == "AO" or ts.bake.selected_to_active)
    ]
    if waiting:
        result["next"] = (
            f"The baked {' and '.join(waiting)} only feed masks until a layer shows them: "
            "edit_stack {op: add_baked, id: new:baked} puts them under every material, so "
            "the model shows its baked detail and exports its occlusion."
        )
    if fitted:
        result["fitted"] = fitted
        result["note"] = (
            "These bake lengths were at their factory values, which suit a model about 2 units "
            "across, and now follow this model's size"
            + (
                ": the cage and the ray reach are measured from the gap between the set's "
                "meshes and their sources"
                if projection
                else ""
            )
            + ". Pass them in settings to choose your own."
        )
    return result
