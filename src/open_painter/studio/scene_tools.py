"""Scene setup for paired assistants: texture sets, named parts and mesh maps."""

import numpy as np

from .contract import MAPS
from .session import meshes, unit
from .values import ToolError, assign

PREFIX = "op_tag_"


def rounded(values, digits=4):
    return [round(float(v), digits) for v in values]


def world_vertices(obj):
    points = np.empty((len(obj.data.vertices), 3), np.float32)
    obj.data.vertices.foreach_get("co", points.ravel())
    matrix = np.asarray(obj.matrix_world, np.float64)
    return points @ matrix[:3, :3].T + matrix[:3, 3]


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
    found = []
    for obj in meshes(scene)[:400]:
        corners = np.asarray([obj.matrix_world @ _vector(c) for c in obj.bound_box], np.float64)
        low, high = corners.min(axis=0), corners.max(axis=0)
        found.append(
            dict(
                name=obj.name,
                faces=len(obj.data.polygons),
                uv_maps=[uv.name for uv in obj.data.uv_layers],
                slots=[
                    slot.material.name if slot.material else None for slot in obj.material_slots
                ],
                center=rounded((low + high) / 2),
                size=rounded(high - low),
                **(dict(shared_mesh=True) if obj.data.users > 1 else {}),
            )
        )
    return dict(
        units=dict(metres_per_unit=unit(context), up="+Z"),
        objects=found,
        texture_sets=[
            set_summary(ts, ts.id == session.current) for ts in scene.open_painter.texture_sets
        ],
    )


def _vector(values):
    from mathutils import Vector

    return Vector(values)


def create_texture_set(session, context, args):
    from ..core import texture_set_manager as sets

    scene = session.require_scene(context)
    chosen = []
    for item in args["objects"]:
        obj = scene.objects.get(item["name"])
        if obj is None or obj.type != "MESH":
            raise ToolError(f"No mesh named {item['name']} in this scene")
        if not obj.data.uv_layers:
            raise ToolError(f"{obj.name} has no UV map. Unwrap it first.")
        if obj.data.users > 1:
            raise ToolError(f"{obj.name} shares its mesh. Make it single-user in Blender first.")
        if obj.material_slots and item["slot"] >= len(obj.material_slots):
            raise ToolError(f"{obj.name} has no material slot {item['slot']}")
        for other in scene.open_painter.texture_sets:
            if any(r.object == obj and r.slot_index == item["slot"] for r in other.assignments):
                raise ToolError(f"{obj.name} slot {item['slot']} already belongs to {other.name}")
        chosen.append((obj, item["slot"]))
    if len(set(chosen)) != len(chosen):
        raise ToolError("Each object and slot can be listed once")
    ts = sets.create(scene, args["name"], int(args["resolution"]))
    identifier = ts.id
    try:
        for obj, slot in chosen:
            sets.assign(scene, ts, obj, slot)
    except Exception:
        index = next(i for i, t in enumerate(scene.open_painter.texture_sets) if t.id == identifier)
        sets.remove(scene, index)
        raise
    session.own(ts)
    return dict(status="Created", texture_set=set_summary(ts, True))


def configure_texture_set(session, context, args):
    project = session.require_scene(context).open_painter
    if "texture_set" in args:
        ts = next((t for t in project.texture_sets if args["texture_set"] in (t.id, t.name)), None)
        if ts is None:
            raise ToolError("No such texture set")
        if ts.id not in session.sets:
            raise ToolError("This session may edit its own sets and the set chosen when pairing")
        session.current = ts.id
    ts = session.target(context)
    # The evaluator first: a deep stack should not start a live rebuild at the new size.
    if "evaluation" in args and ts.preview_backend != args["evaluation"]:
        ts.preview_backend = args["evaluation"]
    if "resolution" in args and ts.resolution != args["resolution"]:
        ts.resolution = args["resolution"]
    return dict(status="Ready", texture_set=set_summary(ts, True))


# ---- parts ----------------------------------------------------------------------------


def components(mesh):
    """The connected shell of every face, numbered from 0 by its first face."""
    vertices, faces = len(mesh.vertices), len(mesh.polygons)
    if not faces:
        return np.zeros(0, np.int64)
    edges = np.empty(len(mesh.edges) * 2, np.int32)
    mesh.edges.foreach_get("vertices", edges)
    a, b = edges.reshape(-1, 2).T
    label = np.arange(vertices)
    while True:
        low = np.minimum(label[a], label[b])
        grown = label.copy()
        np.minimum.at(grown, a, low)
        np.minimum.at(grown, b, low)
        grown = grown[grown]
        if np.array_equal(grown, label):
            break
        label = grown
    starts = np.empty(faces, np.int32)
    mesh.polygons.foreach_get("loop_start", starts)
    corners = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("vertex_index", corners)
    _, first, inverse = np.unique(label[corners[starts]], return_index=True, return_inverse=True)
    rank = np.empty(len(first), np.int64)
    rank[np.argsort(first)] = np.arange(len(first))
    return rank[inverse]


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
    objects = list(dict.fromkeys(ref.object for ref in ts.assignments if ref.object))
    if "object" in args:
        objects = [obj for obj in objects if obj.name == args["object"]]
        if not objects:
            raise ToolError(f"{args['object']} is not assigned to this texture set")
    rows = []
    for obj in objects:
        mesh = obj.data
        part = components(mesh)
        if not len(part):
            continue
        points = world_vertices(obj)
        totals = np.empty(len(mesh.polygons), np.int32)
        mesh.polygons.foreach_get("loop_total", totals)
        corners = np.empty(len(mesh.loops), np.int32)
        mesh.loops.foreach_get("vertex_index", corners)
        owner = np.repeat(part, totals)
        count = int(part.max()) + 1
        low, high = np.full((count, 3), np.inf), np.full((count, 3), -np.inf)
        np.minimum.at(low, owner, points[corners])
        np.maximum.at(high, owner, points[corners])
        faces = np.bincount(part, minlength=count)
        for index in range(count):
            size = high[index] - low[index]
            if size.max() >= args.get("min_size", 0):
                rows.append(
                    [obj.name, index, int(faces[index])]
                    + rounded((low[index] + high[index]) / 2, 3)
                    + rounded(size, 3)
                )
    page = rows[args["offset"] : args["offset"] + args["limit"]]
    end = args["offset"] + len(page)
    return dict(
        columns=["object", "part", "faces", "x", "y", "z", "size_x", "size_y", "size_z"],
        parts=page,
        total=len(rows),
        **(dict(next_offset=end) if end < len(rows) else {}),
    )


def part_numbers(items, count, name):
    chosen = np.zeros(count, bool)
    for item in items:
        first, _, last = item.partition("-")
        if not first.isdigit() or (last and not last.isdigit()):
            raise ToolError(f"parts: use numbers or ranges such as 4-9, not {item}")
        low, high = int(first), int(last or first)
        if low > high or high >= count:
            raise ToolError(f"{name} has parts 0 to {count - 1}, not {item}")
        chosen[low : high + 1] = True
    return chosen


def tag_parts(session, context, args):
    ts = session.target(context)
    objects = list(dict.fromkeys(ref.object for ref in ts.assignments if ref.object))
    by_name = {obj.name: obj for obj in objects}
    shells = {obj.name: components(obj.data) for obj in objects}
    tables = {}
    report = {}
    results = {}
    for tag in args["tags"]:
        if tag["name"] in results:
            raise ToolError(f"{tag['name']} is listed twice")
        chosen = {name: np.zeros(len(shell), bool) for name, shell in shells.items()}
        for rule in tag["rules"]:
            names = list(by_name) if rule["object"] == "*" else [rule["object"]]
            for name in names:
                if name not in by_name:
                    raise ToolError(f"{name} is not assigned to this texture set")
                shell = shells[name]
                hit = np.ones(len(shell), bool)
                if "parts" in rule:
                    count = int(shell.max()) + 1 if len(shell) else 0
                    hit = part_numbers(rule["parts"], count, name)[shell]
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
                    chosen[name] |= hit
        total = int(sum(mask.sum() for mask in chosen.values()))
        if not total:
            raise ToolError(f"{tag['name']}: no faces match its rules")
        results[tag["name"]] = chosen
        report[tag["name"]] = dict(
            faces=total, objects=[name for name, mask in chosen.items() if mask.any()]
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


def write_tag(obj, name, values):
    attributes = obj.data.attributes
    stored = attributes.get(name)
    if stored is not None and (stored.domain, stored.data_type) != ("FACE", "BOOLEAN"):
        raise ToolError(f"{obj.name} already has another attribute named {name}")
    if stored is None:
        # Every mesh carries the tag, so a mask reads it as empty rather than missing.
        stored = attributes.new(name, "BOOLEAN", "FACE")
    stored.data.foreach_set("value", values)


# ---- mesh maps --------------------------------------------------------------------------


def bake_maps(session, context, args):
    """A job: one step per map."""
    from ..baking import bake_manager, history

    ts = session.target(context)
    settings = ts.bake
    assign(settings, args.get("settings", {}), "settings", {kind.lower() for kind in MAPS})
    missing = [kind for kind in args["maps"] if not hasattr(settings, kind.lower())]
    if missing:
        raise ToolError(f"This version cannot bake {', '.join(missing)}")
    for kind in MAPS:
        if hasattr(settings, kind.lower()):
            setattr(settings, kind.lower(), kind in args["maps"])
    identifier = ts.id
    try:
        for index, kind in enumerate(bake_manager.bake_steps(context, ts)):
            yield f"Baking {kind.replace('_', ' ').lower()} ({index + 1} of {len(args['maps'])})"
    except Exception as error:
        history.finish(ts, error=str(error))
        raise
    history.finish(ts)
    ts = next(t for t in context.scene.open_painter.texture_sets if t.id == identifier)
    session.bakes += 1
    return dict(status="Baked", texture_set=set_summary(ts, True))
