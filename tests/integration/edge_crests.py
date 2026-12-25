"""Edge maps of shapes as they are modelled and placed: turned, mirrored, bevelled, chamfered, thin.

A cube with hard edges, standing straight, is the measure. The same cube turned in space has to give
the same map. A bevelled or chamfered edge and the rim of a thin plate have to stand out about as
much, on their crest. What bends all over (a ball, a pipe) and flat sides stay as Cycles bakes them,
and baking leaves the artist's meshes as they were.
"""

import sys
from math import radians
from pathlib import Path
from unittest.mock import patch

import bmesh
import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import open_painter  # noqa: E402

open_painter.register()
from open_painter.baking import crests, cycles_baker  # noqa: E402
from open_painter.core import image_manager as images  # noqa: E402
from open_painter.core import texture_set_manager as sets  # noqa: E402

N, REACH = 512, 0.1
scene = bpy.context.scene
for item in list(scene.objects):
    bpy.data.objects.remove(item, do_unlink=True)


def unwrap(obj):
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    if not obj.data.uv_layers:
        obj.data.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(island_margin=0.02)
    bpy.ops.object.mode_set(mode="OBJECT")
    obj.select_set(False)
    return obj


def box(name, bevel=0.0, segments=3, turn=(0, 0, 0), smooth=True):
    """A two metre cube; a bevel is smooth, with normals that keep its flat sides flat."""
    shape = bmesh.new()
    bmesh.ops.create_cube(shape, size=2)
    if bevel:
        bmesh.ops.bevel(
            shape,
            geom=list(shape.edges),
            offset=bevel,
            segments=segments,
            profile=0.5,
            affect="EDGES",
        )
    mesh = bpy.data.meshes.new(name)
    shape.to_mesh(mesh)
    shape.free()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    if bevel and smooth:
        mesh.shade_smooth()
        total = np.zeros((len(mesh.vertices), 3))
        for polygon in mesh.polygons:
            for vertex in polygon.vertices:
                total[vertex] += np.array(polygon.normal) * polygon.area**2
        total /= np.linalg.norm(total, axis=1, keepdims=True)
        mesh.normals_split_custom_set([total[loop.vertex_index] for loop in mesh.loops])
    obj.rotation_euler = turn
    return unwrap(obj)


def state(obj):
    mesh = obj.data
    corners = np.empty(len(mesh.loops) * 3, np.float32)
    mesh.corner_normals.foreach_get("vector", corners)
    points = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", points)
    names = sorted(item.name for item in mesh.attributes)
    return names, corners.tobytes(), points.tobytes(), len(bpy.data.meshes), len(bpy.data.materials)


def bake(obj):
    ts = sets.create(scene, obj.name, N)
    sets.assign(scene, ts, obj)
    ts.bake.samples, ts.bake.device, ts.bake.margin = 8, "CPU", 4
    bpy.context.view_layer.update()
    before = state(obj)
    image = cycles_baker.bake_curvature_reach(bpy.context, ts, "CURVATURE", REACH)
    values = images.pixels(image)[..., 0].copy()
    assert state(obj) == before, f"{obj.name}: baking changed the mesh or left data behind"
    ts.assignments.clear()
    bpy.data.images.remove(image)
    assert np.isfinite(values).all() and values.min() >= 0 and values.max() <= 1
    return values


def crest(values):
    """How strongly the edges of a map stand out: all but the last hundredth of its texels lie below."""
    return float(np.quantile(values, 0.99))


# 1. A turned cube gives the map of the straight one: the shading normal and the one the Bevel node
# rounds are compared in one space.
hard = bake(box("Hard"))
measure = crest(hard)
assert 0.6 < measure < 0.75, measure
for name, turn in (
    ("lying", (radians(90), 0, 0)),
    ("on its head", (radians(-90), 0, 0)),
    ("turned", (0, 0, radians(90))),
    ("askew", (0.7, 0.4, 1.1)),
):
    values = bake(box("Hard " + name, turn=turn))
    print(
        "TURNED",
        name,
        round(float(values.mean() / hard.mean()), 3),
        round(crest(values), 3),
        flush=True,
    )
    assert abs(values.mean() / hard.mean() - 1) < 0.03, f"{name}: the map changed with the pose"
    assert abs(crest(values) - measure) < 0.02, name

# 2. Edges as they are modelled stand out as much as hard ones.
plate, thin = box("Plate"), box("Thin plate", 0.02)
plate.scale.z, thin.scale.z = 0.02, 0.04
mirrored = box("Mirrored", 0.05)
mirrored.scale.x = -1
shapes = {
    "a narrow bevel": box("Narrow", 0.02),
    "a bevel half as wide as the reach": box("Wide", 0.05),
    "a bevel of one step": box("Step", 0.05, 1),
    "a flat-shaded chamfer": box("Chamfer", 0.05, 1, smooth=False),
    "a mirrored bevel": mirrored,
    "a bevel askew": box("Askew", 0.05, turn=(0.7, 0.4, 1.1)),
    "the rim of a thin plate": plate,
    "the rim of a thin bevelled plate": thin,
}
held = {}
for name, obj in shapes.items():
    values = held[name] = bake(obj)
    print("CREST", name, round(crest(values), 3), flush=True)
    assert crest(values) > 0.85 * measure, (
        f"{name} hardly shows: {crest(values):.2f} of {measure:.2f}"
    )
# Its flat sides are no edge: most of the map stays black.
assert (held["a bevel half as wide as the reach"] < 0.02).mean() > 0.8

# 3. What the step is for: without it these edges are next to invisible.
with patch.object(crests, "harden", lambda *_: None):
    for name in ("a bevel half as wide as the reach", "a flat-shaded chamfer"):
        plain = bake(shapes[name])
        print("WITHOUT", name, round(crest(plain), 3), flush=True)
        assert crest(plain) < 0.5 * crest(held[name]), name

# 4. Round things have no edges to find.
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.08)
ball = bpy.context.object
ball.name = "Ball"
ball.data.shade_smooth()
bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.05, depth=2, end_fill_type="NOTHING")
pipe = bpy.context.object
pipe.name = "Pipe"
pipe.data.shade_smooth()
for obj in (ball, pipe):
    obj.select_set(False)
    unwrap(obj)
    values = bake(obj)
    with patch.object(crests, "harden", lambda *_: None):
        np.testing.assert_array_equal(values, bake(obj), err_msg=f"{obj.name} is round all over")

open_painter.unregister()
print("EDGE_CRESTS_PASS", flush=True)
