"""Faces that share texels: a bake follows the side in sight, not whichever comes last in the file."""

import sys
from pathlib import Path
from unittest.mock import patch

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import open_painter
from open_painter.baking import corrections, cycles_baker, diagnostics
from open_painter.baking.maps.utility import bake_utility
from open_painter.core import image_manager as images
from open_painter.core import texture_set_manager as sets
from open_painter.geometry import shared_texels

SIDE = 512
BOARD = (0.55, 0.05, 0.95, 0.45)  # where the wood lies in the layout
PLATE = (0.05, 0.05, 0.45, 0.45)
INSIDE = slice(int(0.07 * SIDE), int(0.43 * SIDE))  # the texels well within the plate


def model(name, faces, scale=(1, 1, 1)):
    """An object of separate quads: each a (corners in space, corners in the layout) pair."""
    mesh = bpy.data.meshes.new(name)
    points = [point for corners, _ in faces for point in corners]
    mesh.from_pydata(points, [], [tuple(range(i, i + 4)) for i in range(0, len(points), 4)])
    layer = mesh.uv_layers.new(name="Layout")
    layer.data.foreach_set(
        "uv", np.array([uv for _, own in faces for uv in own], np.float32).ravel()
    )
    obj = bpy.data.objects.new(name, mesh)
    obj.scale = scale
    bpy.context.scene.collection.objects.link(obj)
    return obj


def flat(z, box, half=0.5, down=False, middle=(0, 0)):
    """A square at height z, laid out into ``box`` as seen from above."""
    x, y = middle
    corners = [
        (x - half, y - half, z),
        (x + half, y - half, z),
        (x + half, y + half, z),
        (x - half, y + half, z),
    ]
    u0, v0, u1, v1 = box
    uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    return (corners[::-1], uv[::-1]) if down else (corners, uv)


def texture_set(name, *objects):
    ts = sets.create(bpy.context.scene, name, SIDE)
    # A file stores no value that equals the default: another default would make its maps stale.
    assert ts.bake.samples == 32 and ts.bake.bl_rna.properties["samples"].default == 16
    for obj in objects:
        sets.assign(bpy.context.scene, ts, obj)
    ts.bake.samples, ts.bake.device, ts.bake.margin = 16, "CPU", 2
    ts.bake.ao_scope, ts.bake.ao_distance = "SET", 1.0
    bpy.context.view_layer.update()
    return ts


def drop(ts):
    objects = {ref.object for ref in ts.assignments}
    scene = bpy.context.scene.open_painter
    scene.texture_sets.remove(
        next(i for i, item in enumerate(scene.texture_sets) if item.id == ts.id)
    )
    for obj in objects:
        bpy.data.objects.remove(obj)


def occlusion(ts, regions=None):
    image = (
        cycles_baker.bake(bpy.context, ts, "AO")
        if regions is None
        else cycles_baker.bake_faces(bpy.context, ts, "AO", regions)
    )
    values = images.pixels(image)[..., 0].copy()
    bpy.data.images.remove(image)
    return values


def data(ts, kind):
    image = bake_utility(ts, kind)
    values = images.pixels(image)[..., :3].copy()
    bpy.data.images.remove(image)
    return values


def at(values, u, v):
    return values[int(v * SIDE), int(u * SIDE)]


def by_file_order(call, *arguments):
    """The same bake without the rule: what the last face of the file leaves behind."""
    with patch.object(shared_texels, "giving_way", lambda *_: None):
        return call(*arguments)


def plate(scale=(1, 1, 1)):
    """A lock plate on a board. Its back comes last in the file and lies under it in the layout,
    a little larger than the front, as one unwrapped from the front does."""
    wood = model("board", [flat(0.0, BOARD, half=2.0)])
    larger = (PLATE[0], PLATE[1], PLATE[2] + 0.05, PLATE[3])
    back = flat(0.001, larger, down=True)
    return wood, model("lock", [flat(0.05, PLATE), back], scale)


def plate_shows_its_front():
    for scale in ((1, 1, 1), (-1, 1, 1)):
        ts = texture_set("Plate", *plate(scale))
        lock = bpy.data.objects["lock"]
        assert at(by_file_order(occlusion, ts), 0.25, 0.25) < 0.1, "the setup must show the fault"
        ao = occlusion(ts)
        assert ao[INSIDE, INSIDE].min() > 0.9, (scale, float(ao[INSIDE, INSIDE].min()))
        # What the back keeps to itself still holds its own bake: dark against the board.
        assert at(ao, 0.48, 0.25) < 0.1, float(at(ao, 0.48, 0.25))
        assert np.allclose(at(data(ts, "WORLD_NORMAL"), 0.25, 0.25), (0.5, 0.5, 1.0), atol=0.01)
        assert np.allclose(
            at(by_file_order(data, ts, "WORLD_NORMAL"), 0.25, 0.25), (0.5, 0.5, 0.0), atol=0.01
        )
        height = data(ts, "POSITION")[..., 2]
        assert abs(at(height, 0.25, 0.25) - 1.0) < 0.01, float(at(height, 0.25, 0.25))
        ids, count = corrections.face_map(bpy.context, ts)[lock]
        assert count == 2 and at(ids, 0.25, 0.25) == 0 and at(ids, 0.48, 0.25) == 1
        # A partial bake of both faces, as a painted correction asks for one.
        part = occlusion(ts, {lock: {0, 1}})
        assert part[INSIDE, INSIDE].min() > 0.9 and at(part, 0.48, 0.25) < 0.1
        found = [
            (i.severity, i.message)
            for i in diagnostics.inspect(ts, evaluated=True)
            if "share texels" in i.message or "bleed" in i.message
        ]
        assert found == [("INFO", diagnostics.SETTLED)], found
        drop(ts)


def objects_over_one_another():
    """The buried object comes last: its name sorts after the one in sight."""
    cover = model("a cover", [flat(0.05, PLATE)])
    buried = model("b buried", [flat(0.02, PLATE)])
    ts = texture_set("Stack", cover, buried)
    assert at(by_file_order(occlusion, ts), 0.25, 0.25) < 0.1
    assert at(occlusion(ts), 0.25, 0.25) > 0.9
    assert abs(at(data(ts, "POSITION"), 0.25, 0.25)[2] - 1.0) < 0.01
    drop(ts)


def shells():
    """A closed box with an inner shell laid out over the outer one, as Solidify leaves it."""

    def box(half, inward):
        faces = []
        for axis in range(3):
            for sign in (-1, 1):
                u, v = np.eye(3)[(axis + 1) % 3], np.eye(3)[(axis + 2) % 3]
                normal = np.eye(3)[axis] * sign
                if sign < 0:
                    u, v = v, u
                corners = [
                    half * (normal - u - v),
                    half * (normal + u - v),
                    half * (normal + u + v),
                    half * (normal - u + v),
                ]
                k = axis * 2 + (sign > 0)
                x, y = 0.05 + 0.32 * (k % 3), 0.05 + 0.45 * (k // 3)
                uv = [(x, y), (x + 0.25, y), (x + 0.25, y + 0.35), (x, y + 0.35)]
                corners = [tuple(map(float, c)) for c in corners]
                faces.append((corners[::-1], uv[::-1]) if inward else (corners, uv))
        return faces

    ts = texture_set("Case", model("case", box(0.5, False) + box(0.45, True)))
    before, after = by_file_order(occlusion, ts), occlusion(ts)
    for k in range(6):
        u, v = 0.05 + 0.32 * (k % 3) + 0.125, 0.05 + 0.45 * (k // 3) + 0.175
        assert at(before, u, v) < 0.6 and at(after, u, v) > 0.95, (
            k,
            float(at(before, u, v)),
            float(at(after, u, v)),
        )
    drop(ts)


def both_in_sight_keep_the_order_of_the_file():
    """Two halves of a mirrored part, side by side in the open: nothing changes for them."""
    ts = texture_set(
        "Halves",
        model(
            "halves",
            [
                flat(0.0, PLATE, middle=(-1, 0)),
                flat(0.3, PLATE, middle=(1, 0)),
            ],
        ),
    )
    with patch.object(shared_texels, "_giving_way", wraps=shared_texels._giving_way) as asked:
        shared_texels._answers.clear()
        ao = occlusion(ts)
        assert asked.call_count == 1, "one layout is compared once"
        occlusion(ts)
        assert asked.call_count == 1
    assert shared_texels._answers and all(
        answer is None for answer in shared_texels._answers.values()
    )
    assert np.array_equal(ao, by_file_order(occlusion, ts))
    assert at(data(ts, "POSITION"), 0.25, 0.25)[2] > 0.99, "the last one stays"
    messages = [i.message for i in diagnostics.inspect(ts, evaluated=True)]
    assert (
        any(m.startswith(diagnostics.STACKED) for m in messages)
        and diagnostics.SETTLED not in messages
    )
    drop(ts)


def the_mesh_changes_between_two_bakes():
    """What was found for a mesh is found again once it has other faces, though the triangles are
    the same ones: here a face in a slot that this set does not bake is cut along its diagonal."""
    lock = model(
        "lock", [flat(0.05, PLATE), flat(0.001, PLATE, down=True), flat(0.0, BOARD, half=2.0)]
    )
    mesh = lock.data
    for name in ("iron", "wood"):
        mesh.materials.append(bpy.data.materials.new(name))
    mesh.polygons[2].material_index = 1
    lock.active_material_index = 0
    ts = texture_set("Cut", lock)
    beneath = at(by_file_order(occlusion, ts), 0.25, 0.25)
    assert beneath < 0.1, "the setup must have a side that gives way"
    first = occlusion(ts)
    assert first[INSIDE, INSIDE].min() > 0.9
    points = [tuple(vertex.co) for vertex in mesh.vertices]
    layout = [tuple(corner.uv) for corner in mesh.uv_layers[0].data]
    mesh.clear_geometry()
    mesh.from_pydata(points, [], [(0, 1, 2, 3), (4, 5, 6, 7), (8, 9, 10), (8, 10, 11)])
    layer = mesh.uv_layers.new(name="Layout")
    corners = [*range(8), 8, 9, 10, 8, 10, 11]
    layer.data.foreach_set("uv", np.array([layout[i] for i in corners], np.float32).ravel())
    for index in (2, 3):
        mesh.polygons[index].material_index = 1
    bpy.context.view_layer.update()
    assert np.array_equal(occlusion(ts), first)
    drop(ts)


def a_layout_of_countless_cards():
    """Leaves by the thousand over one another keep the file's order, before the model is built
    for looking out from each of them."""
    ts = texture_set("Leaves", *plate())
    shared_texels._answers.clear()
    with patch.object(shared_texels, "BUDGET", 1), patch("mathutils.bvhtree.BVHTree") as tree:
        ao = occlusion(ts)
        assert not tree.FromPolygons.called
    assert list(shared_texels._answers.values()) == [None]
    shared_texels._answers.clear()
    assert np.array_equal(ao, by_file_order(occlusion, ts))
    drop(ts)


if __name__ == "__main__":
    open_painter.register()
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        for check in (
            plate_shows_its_front,
            objects_over_one_another,
            shells,
            both_in_sight_keep_the_order_of_the_file,
            the_mesh_changes_between_two_bakes,
            a_layout_of_countless_cards,
        ):
            check()
            print("  ok", check.__name__, flush=True)
        print("BAKE_SHARED_TEXELS_PASS")
    finally:
        open_painter.unregister()
