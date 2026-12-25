"""Non-destructive bake diagnostics with explicit cost and severity."""
from dataclasses import dataclass
import bpy
import numpy as np

# Last explicit inspection per (scene, texture set); runtime only, never saved.
_last = {}


@dataclass(frozen=True)
class Issue:
    severity: str
    message: str
    object_name: str = ''
    faces: tuple = ()


def inspect(ts, evaluated=False):
    issues = []
    if not ts.assignments:
        issues.append(Issue('ERROR', 'No target material slots assigned'))
    for ref in ts.assignments:
        obj = ref.object
        if obj is None or obj.type != 'MESH':
            issues.append(Issue('ERROR', 'Missing mesh target', ref.object_name))
            continue
        if ref.slot_index < 0 or ref.slot_index >= len(obj.material_slots):
            issues.append(Issue('ERROR', 'Assigned material slot is missing', obj.name))
        if not obj.data.uv_layers:
            issues.append(Issue('ERROR', 'Render UV map is missing', obj.name))
        scale = np.linalg.norm(np.asarray(obj.matrix_world)[:3,:3], axis=0)
        if np.min(scale) < 1e-8:
            issues.append(Issue('ERROR', 'Singular object scale', obj.name))
        elif not np.allclose(scale, scale[0]):
            issues.append(Issue('WARNING', 'Non-uniform scale: cage distance uses world units', obj.name))
    settings = ts.bake
    if (settings.normal or settings.ao) and settings.selected_to_active and not any(r.object for r in settings.high_objects):
        issues.append(Issue('ERROR', 'High-poly source list is empty'))
    if settings.normal or settings.ao:
        from .pairing import groups
        from .cages import validate_topology
        try:
            parts = groups(ts)
            if evaluated:
                # ``validate_topology`` stages from the context's scene and layer: the set's
                # scene, in the layer the CPU reference evaluates the targets in.
                from ..geometry.snapshots import view_layer_for
                scene = ts.id_data
                lows = [part.low for part in parts]
                with bpy.context.temp_override(scene=scene, view_layer=view_layer_for(scene, lows)):
                    for part in parts:
                        if part.cage:
                            validate_topology(part.low, part.cage)
        except ValueError as exc:
            issues.append(Issue('ERROR', str(exc)))
    if not evaluated or any(i.severity == 'ERROR' for i in issues):
        return issues
    from ..geometry.snapshots import targets
    with targets(ts) as meshes:
        shared = []  # (uv triangle, object index, polygon index) for exact overlap analysis
        for index, target in enumerate(meshes):
            triangles = target['triangles']
            if not triangles:
                continue
            loops = np.asarray([tri.loops[:] for tri in triangles], np.int64)
            polygon = np.asarray([tri.polygon_index for tri in triangles], np.int64)
            area = np.asarray([tri.area for tri in triangles], np.float64)
            uv = target['uv'][loops].astype(np.float64)
            a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
            degenerate = (np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) < 1e-12) | (area < 1e-12)
            outside = np.any((uv < -1e-6) | (uv > 1 + 1e-6), axis=(1, 2))
            if degenerate.any():
                issues.append(Issue('WARNING', 'Degenerate geometry or UV triangles', target['object'].name,
                                    tuple(int(f) for f in np.unique(polygon[degenerate]))))
            if outside.any():
                from ..geometry.udim import tile_numbers
                tiles, invalid = tile_numbers(uv[~degenerate] if degenerate.any() else uv)
                spread = ', '.join(str(t) for t in tiles if t != 1001)
                message = 'UVs outside the single supported tile; wrapping may be intentional'
                if spread:
                    message += f'. Faces also cover UDIM tile(s) {spread}; create UDIM texture sets to author those tiles'
                if invalid:
                    message += '; some faces lie outside the 1001-2000 UDIM range'
                issues.append(Issue('WARNING', message, target['object'].name,
                                    tuple(int(f) for f in np.unique(polygon[outside]))))
            shared.append((uv[~degenerate], np.full(int((~degenerate).sum()), index, np.int64), polygon[~degenerate]))
        from ..geometry.shared_texels import of_targets
        n = int(ts.resolution)
        issues.extend(_overlap_issues(meshes, shared, .25 / n, of_targets(ts, meshes, n)))
    return issues


# What an overlap finding says of a mesh whose faces lie over those of other meshes of the set.
ALSO_OVERLAPS = '; also overlaps '
# What it says of faces that are copies of one another in UV space, and of those turned over.
STACKED = 'Stacked or mirrored UV islands share texels; deliberate on symmetric assets'
MIRRORED = 'mirrored face(s)'
# What it says where the bakes know which face to follow (``geometry.shared_texels``).
SETTLED = 'Faces that are hidden share texels with faces in sight; bakes follow the ones in sight'


def _overlap_issues(meshes, shared, eps, beneath=None):
    """Exact triangle overlap across every object sharing this texture set.

    ``eps`` is the overlap depth, in UV units, below which touching faces are
    not reported; the caller derives it from texel size at the authored
    resolution. Partial overlaps bleed bakes between unrelated surfaces. Stacked faces
    (identical, possibly mirrored, polygon corner sets) share texels
    deliberately on symmetric assets, so they are reported separately and less
    severely. A face is stacked when every one of its corners is a corner of the
    faces it lies on: copies of a quad may be cut along either diagonal, as in any
    file that stores triangles, so one of their triangles alone would look partial.
    ``beneath`` names, per object, the faces that give shared texels to others: a bake
    settles such an overlap by itself.
    """
    from ..geometry import uv_overlap
    if not shared:
        return []
    uv = np.concatenate([item[0] for item in shared])
    owner = np.concatenate([item[1] for item in shared])
    polygon = np.concatenate([item[2] for item in shared])
    if len(uv) < 2:
        return []
    label = owner * (polygon.max() + 1) + polygon
    try:
        partial, stacked, _ = uv_overlap.overlaps(uv, eps=eps, exclude_same=label)
    except ValueError as exc:
        return [Issue('INFO', str(exc))]
    pairs = np.concatenate((partial, stacked), axis=1)
    settled = pairs[:, :0]
    if beneath is not None and pairs.shape[1]:
        under = np.asarray([beneath[o] is not None and beneath[o][p] for o, p in zip(owner, polygon)], bool)
        known = under[pairs[0]] | under[pairs[1]]
        settled, pairs = pairs[:, known], pairs[:, ~known]
    if not pairs.shape[1] and not settled.shape[1]:
        return []
    held, met, winding = {}, {}, {}   # per face: its corners, those of the faces it lies on, its turn
    for index in np.unique(pairs):
        item = (int(owner[index]), int(polygon[index]))
        if item in held:
            continue
        target = meshes[item[0]]
        corners = target['uv'][list(target['mesh'].polygons[item[1]].loop_indices)]
        held[item], met[item] = set(map(tuple, np.round(corners, 5))), set()
        x, y = corners[:, 0], corners[:, 1]
        winding[item] = np.sign(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
    faces_met = [((int(owner[i]), int(polygon[i])), (int(owner[j]), int(polygon[j]))) for i, j in pairs.T]
    for a, b in faces_met:
        met[a] |= held[b]
        met[b] |= held[a]
    stacks = {item for item in held if held[item] <= met[item]}
    same = np.asarray([a in stacks and b in stacks for a, b in faces_met], bool)
    mirrored = np.asarray([winding[a] != winding[b] for a, b in faces_met], bool) & same
    issues = []
    for severity, members, flags, message in (
        ('WARNING', pairs[:, ~same], None, 'Partially overlapping UVs bleed between bakes'),
        ('INFO', pairs[:, same], mirrored[same], STACKED),
        ('INFO', settled, None, SETTLED),
    ):
        if not members.shape[1]:
            continue
        flat = np.concatenate(members)
        for index, target in enumerate(meshes):
            faces = np.unique(polygon[flat[owner[flat] == index]])
            if not len(faces):
                continue
            detail = message
            if flags is not None and flags.any():
                mirrored_faces = len({(int(owner[t]), int(polygon[t])) for t in np.concatenate(members[:, flags])
                                      if owner[t] == index})
                if mirrored_faces:
                    detail += f' ({mirrored_faces} {MIRRORED})'
            others = sorted({meshes[o]['object'].name for o in np.unique(owner[flat]) if o != index})
            if others:
                detail += ALSO_OVERLAPS + ', '.join(others)
            issues.append(Issue(severity, detail, target['object'].name, tuple(int(f) for f in faces)))
    return issues


RAY_SAMPLES = 20000


def _staged_sources(scene, parts, stack):
    """(staged copies of the sources no layer evaluates, the depsgraph of the rest)."""
    from ..geometry.snapshots import depsgraph_for, evaluable, view_layer_for
    from .render_geometry import scope
    others = list(dict.fromkeys(obj for part in parts.values() for obj in (*part.sources, part.cage) if obj))
    live = set(evaluable(scene, others))
    depsgraph = depsgraph_for(scene, [*parts, *live])
    asleep = list(dict.fromkeys(source for part in parts.values() for source in part.sources if source not in live))
    staged = {}
    if asleep:
        lows = list(parts)
        stack.enter_context(bpy.context.temp_override(scene=scene, view_layer=view_layer_for(scene, lows)))
        staged = stack.enter_context(scope(bpy.context, asleep, required=lows))
    return staged, depsgraph


def _source_trees(part, staged, depsgraph):
    """(BVH tree, world-to-source matrix, source-to-world matrix) of each of a part's sources."""
    import bmesh
    from mathutils.bvhtree import BVHTree
    trees = []
    for source in part.sources:
        if source in staged:
            copy = staged[source]
            shell = bmesh.new()
            try:
                shell.from_mesh(copy.data)
                tree = BVHTree.FromBMesh(shell)
            finally:
                shell.free()
            placed = copy.matrix_world.copy()
        else:
            tree = BVHTree.FromObject(source, depsgraph)
            placed = source.matrix_world
        trees.append((tree, np.asarray(placed.inverted(), np.float64), np.asarray(placed, np.float64)))
    return trees


def _surface_samples(target, count, rng):
    """Area-weighted points on an evaluated target: (points, normals, barycentric weights,
    triangle vertex indices, triangle polygon indices, the sampled triangles); None without area."""
    triangles = target['triangles']
    vertices = np.asarray([tri.vertices[:] for tri in triangles], np.int64)
    loops = np.asarray([tri.loops[:] for tri in triangles], np.int64)
    polygon = np.asarray([tri.polygon_index for tri in triangles], np.int64)
    area = np.asarray([tri.area for tri in triangles], np.float64)
    if area.sum() <= 0:
        return None
    pick = rng.choice(len(triangles), size=count, p=area / area.sum())
    r1, r2 = rng.random((2, count))
    root = np.sqrt(r1)
    bary = np.stack(((1 - root), root * (1 - r2), root * r2), 1)
    points = np.einsum('nk,nkj->nj', bary, target['positions'][vertices[pick]])
    normals = np.einsum('nk,nkj->nj', bary, target['world_normals'][loops[pick]])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    return points, normals, bary, vertices, polygon, pick


def _source_points(source, staged, depsgraph):
    """World positions of a source's vertices, as the bake receives them."""
    if source in staged:
        copy = staged[source]
        mesh, placed = copy.data, copy.matrix_world
    else:
        evaluated = source.evaluated_get(depsgraph)
        mesh, placed = evaluated.data, evaluated.matrix_world
    local = np.empty((len(mesh.vertices), 3), np.float32)
    mesh.vertices.foreach_get('co', local.ravel())
    world = np.asarray(placed, np.float64)
    return local @ world[:3, :3].T + world[:3, 3]


def _cage_normals(target):
    """Vertex normals of a target as it stands in the world: the directions its cage leans in."""
    positions = np.asarray(target['positions'], np.float64)
    triangles = np.asarray(target['all_tri_vertices'], np.int64)
    corners = positions[triangles]
    faces = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    faces /= np.maximum(np.linalg.norm(faces, axis=1, keepdims=True), 1e-30)
    total = np.zeros_like(positions)
    for corner in range(3):
        one = corners[:, (corner + 1) % 3] - corners[:, corner]
        other = corners[:, (corner + 2) % 3] - corners[:, corner]
        lengths = np.linalg.norm(one, axis=1) * np.linalg.norm(other, axis=1)
        angle = np.arccos(np.clip(np.einsum('ij,ij->i', one, other) / np.maximum(lengths, 1e-30), -1, 1))
        np.add.at(total, triangles[:, corner], faces * angle[:, None])
    total /= np.maximum(np.linalg.norm(total, axis=1, keepdims=True), 1e-30)
    return -total if target['mirrored'] else total


def source_gap(ts, reach, samples=100000, seed=0):
    """How far the high-poly sources stand from the low-poly targets they bake onto:
    {target object: (outside, inside)} in world units, or None when nothing could be measured.

    Every measure starts from the source, where the detail is: a vertex of a source belongs
    to the nearest point of its target's surface, outside it or inside. The distance is the
    one a bake ray travels between the two. A ray follows the cage, which leans with the
    target's vertex normals: beside a hard edge it crosses a raised badge, or the rounding of
    the source's own edge, well before it has gone the badge's height. The largest distance
    on each side is kept, so small detail counts as much as a wide panel. A vertex farther
    than ``reach`` from every target is another part of the model, not a surface's detail,
    and is left out. A cage of ``outside`` and rays that go ``inside`` below the surface
    reach the whole source without starting past thin or neighbouring geometry.
    """
    from contextlib import ExitStack
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from mathutils.interpolate import poly_3d_calc
    from ..geometry.snapshots import targets
    from .corrections import unit_scale
    from .pairing import groups
    parts = {part.low: part for part in groups(ts)}
    if not any(part.sources for part in parts.values()):
        return None
    rng = np.random.default_rng(seed)
    found = {}
    with ExitStack() as stack:
        staged, depsgraph = _staged_sources(ts.id_data, parts, stack)
        meshes = stack.enter_context(targets(ts))
        # Targets that bake from the same sources are one surface to those sources.
        shared = {}
        for target in meshes:
            part = parts.get(target['object'])
            if part is not None and part.sources and len(target['tri_vertices']):
                shared.setdefault(part.sources, []).append(target)
        clouds = {}
        for sources in shared:
            for source in sources:
                if source not in clouds:
                    clouds[source] = _source_points(source, staged, depsgraph)
        total = sum(len(cloud) for cloud in clouds.values())
        if total > samples:
            # The same share of every source, and never so few that a small part goes unread.
            for source, cloud in clouds.items():
                keep = min(len(cloud), max(int(len(cloud) * samples / total), 500))
                clouds[source] = cloud[rng.choice(len(cloud), size=keep, replace=False)]
        for sources, lows in shared.items():
            places, leans, faces, owners = [], [], [], []
            for target in lows:
                first = len(places)
                places.extend(Vector(place) for place in np.asarray(target['positions'], np.float64))
                leans.extend(Vector(lean) for lean in _cage_normals(target))
                # A cage Blender pushes out itself keeps its length across a face; one built
                # as a mesh (an unevenly scaled target) is lower between its vertices.
                owner = (target['object'], -1.0 if target['mirrored'] else 1.0,
                         unit_scale(target['object'].matrix_world) is None)
                triangles = (np.asarray(target['tri_vertices'], np.int64) + first).tolist()
                faces.extend(triangles)
                owners.extend([owner] * len(triangles))
            tree = BVHTree.FromPolygons(places, faces)
            for source in sources:
                for point in clouds[source]:
                    place = Vector(point)
                    location, normal, face, distance = tree.find_nearest(place, reach)
                    if location is None:
                        continue
                    low, facing, meshed = owners[face]
                    corners = faces[face]
                    weights = poly_3d_calc([places[index] for index in corners], location)
                    lean = sum((leans[index] * weight for index, weight in zip(corners, weights)), Vector())
                    along = lean.dot(normal) * facing
                    if not meshed:
                        along /= max(lean.length, 1e-12)
                    gap = found.setdefault(low, [0.0, 0.0])
                    side = 0 if (place - location).dot(normal) * facing > 0 else 1
                    # At most four times the plain distance: past that the cage hardly leaves
                    # the surface, and no length of it would reach.
                    gap[side] = max(gap[side], distance / max(along, 0.25))
    return {low: (float(out), float(back)) for low, (out, back) in found.items()} or None


def ray_coverage(ts, samples=RAY_SAMPLES, seed=0):
    """Sampled cage-ray misses per assigned low-poly object; a bounded estimate.

    Rays follow the bake configuration: from an automatic cage they start at
    the surface point pushed out along its corner normal by the extrusion and
    travel inward; from a custom cage they start at the corresponding cage
    point and travel toward the low-poly point. A ray counts as a hit when any
    high-poly source is met within the configured maximum distance (or at any
    distance when that is zero). Misses are reported as a fraction of sampled
    rays with the faces that contained them. This is not exact coverage.
    """
    from mathutils import Vector
    from ..geometry.snapshots import targets
    from .pairing import groups
    settings = ts.bake
    if not settings.selected_to_active or not (settings.normal or settings.ao):
        return []
    parts = {part.low: part for part in groups(ts)}
    if not any(part.sources for part in parts.values()):
        return []
    extrusion = settings.cage_extrusion if settings.separate_cage_distance else settings.ray_distance
    limit = settings.ray_distance if settings.ray_distance > 0 else None
    scene = ts.id_data
    # Sources and cages are read from the layer the targets are evaluated in (``targets``
    # below). A source disabled in viewports has no evaluated mesh there: it is read from a
    # staged copy, the geometry and place the bake itself gives it.
    from contextlib import ExitStack
    rng = np.random.default_rng(seed)
    issues = []
    with ExitStack() as stack:
        staged, depsgraph = _staged_sources(scene, parts, stack)
        meshes = stack.enter_context(targets(ts))
        weights = np.asarray([sum(tri.area for tri in target['triangles']) for target in meshes], np.float64)
        shares = np.maximum(np.round(weights / max(weights.sum(), 1e-12) * samples).astype(int), 1)
        for target, count in zip(meshes, shares):
            part = parts.get(target['object'])
            if part is None or not part.sources:
                continue
            sampled = _surface_samples(target, int(count), rng)
            if sampled is None:
                continue
            points, normals, bary, vertices, polygon, pick = sampled
            if settings.cage_mode == 'CUSTOM' and part.cage is not None:
                cage = part.cage.evaluated_get(depsgraph)
                cage_mesh = cage.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
                try:
                    if len(cage_mesh.vertices) != len(target['mesh'].vertices):
                        issues.append(Issue('ERROR', 'Custom cage vertex count differs from the evaluated low-poly mesh',
                                            target['object'].name))
                        continue
                    local = np.empty((len(cage_mesh.vertices), 3), np.float32)
                    cage_mesh.vertices.foreach_get('co', local.ravel())
                    world = np.asarray(cage.matrix_world, np.float64)
                    cage_positions = local @ world[:3, :3].T + world[:3, 3]
                finally:
                    cage.to_mesh_clear()
                origins = np.einsum('nk,nkj->nj', bary, cage_positions[vertices[pick]])
                directions = points - origins
                lengths = np.linalg.norm(directions, axis=1, keepdims=True)
                directions = np.where(lengths > 1e-12, directions / np.maximum(lengths, 1e-12), -normals)
                cage_label = f"custom cage '{part.cage.name}'"
            else:
                offset = extrusion if settings.cage_mode == 'AUTO' else 0.0
                origins = points + normals * offset
                directions = -normals
                cage_label = f'automatic cage extruded {offset:g}' if offset else 'the surface with no cage'
            trees = _source_trees(part, staged, depsgraph)
            missed = np.ones(len(points), bool)
            for tree, inverse, world in trees:
                for index in np.flatnonzero(missed):
                    origin = inverse[:3, :3] @ origins[index] + inverse[:3, 3]
                    direction = inverse[:3, :3] @ directions[index]
                    hit = tree.ray_cast(Vector(origin), Vector(direction))
                    if hit[0] is None:
                        continue
                    if limit is None:
                        missed[index] = False
                        continue
                    location = world[:3, :3] @ np.asarray(hit[0], np.float64) + world[:3, 3]
                    if np.linalg.norm(location - origins[index]) <= limit + 1e-9:
                        missed[index] = False
            misses = int(missed.sum())
            fraction = misses / len(points)
            faces = tuple(int(f) for f in np.unique(polygon[pick[missed]]))
            message = (f'{misses} of {len(points)} sampled rays from {cage_label} missed the high-poly sources '
                       f'({fraction:.1%}); a sampled estimate, not exact coverage')
            issues.append(Issue('WARNING' if fraction > .01 else 'INFO', message, target['object'].name, faces))
    return issues


def run(ts, rays=True):
    """Explicit evaluated inspection; the result is retained for the panel."""
    from ..evaluation.resource_keys import key_for
    issues = list(inspect(ts, evaluated=True))
    if rays and not any(issue.severity == 'ERROR' for issue in issues):
        issues.extend(ray_coverage(ts))
    issues = tuple(issues)
    _last[key_for(ts.id_data, ts)] = issues
    return issues


def last(ts):
    from ..evaluation.resource_keys import key_for
    return _last.get(key_for(ts.id_data, ts), ())


def forget(ts=None):
    if ts is None:
        _last.clear()
    else:
        from ..evaluation.resource_keys import key_for
        _last.pop(key_for(ts.id_data, ts), None)


def select_faces(ts, issues):
    """Select reported faces on the base meshes; selection is the only change.

    Evaluated polygon indices only address base faces when no modifier changed
    the face count, so such objects are reported instead of guessed.
    """
    selected, skipped = {}, []
    for issue in issues:
        if not issue.faces:
            continue
        selected.setdefault(issue.object_name, set()).update(issue.faces)
    objects = {ref.object.name: ref.object for ref in ts.assignments if ref.object}
    for name, faces in selected.items():
        obj = objects.get(name)
        if obj is None or obj.type != 'MESH':
            skipped.append(name)
            continue
        mesh = obj.data
        if max(faces) >= len(mesh.polygons):
            skipped.append(name)
            continue
        # The layer the issues were found in: another one may evaluate the target to its
        # base mesh and pass evaluated indices off as base faces.
        from ..geometry.snapshots import depsgraph_for
        try:
            evaluated = obj.evaluated_get(depsgraph_for(ts.id_data, [obj]))
        except ValueError:
            skipped.append(name)
            continue
        if len(evaluated.data.polygons) != len(mesh.polygons):
            skipped.append(name)
            continue
        if obj.mode == 'EDIT':
            import bmesh
            bm = bmesh.from_edit_mesh(mesh)
            bm.faces.ensure_lookup_table()
            for face in bm.faces:
                face.select_set(face.index in faces)
            bm.select_flush_mode()
            bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        else:
            flags = np.zeros(len(mesh.polygons), bool)
            flags[list(faces)] = True
            mesh.polygons.foreach_set('select', flags)
            mesh.vertices.foreach_set('select', np.zeros(len(mesh.vertices), bool))
            mesh.edges.foreach_set('select', np.zeros(len(mesh.edges), bool))
            mesh.update()
    return {name: len(faces) for name, faces in selected.items() if name not in skipped}, skipped
