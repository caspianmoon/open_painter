"""Cycles renders for the Open Painter material studies. All maps are generated
locally with scripts/workshop_studies.py. Run this script in isolated Blender after
generating 1024 maps. OP_SHOTS selects comma-separated views. OP_DRAFT=1 for proofs.
"""

import math
import os
from math import cos, hypot, pi, sin
from pathlib import Path

import bpy
from mathutils import Vector

OUT = Path.cwd() / ".blender-test" / "studies"
DRAFT = os.getenv("OP_DRAFT") == "1"
VIEWS = os.getenv("OP_SHOTS", "hero").split(",")
scene = bpy.context.scene
for obj in list(scene.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
scene.render.engine = "CYCLES"
scene.cycles.samples = 6 if DRAFT else 32
scene.cycles.use_denoising = True
scene.cycles.use_auto_tile = True
scene.cycles.tile_size = 512
scene.cycles.max_bounces = 12
scene.cycles.transmission_bounces = 10
scene.cycles.sample_clamp_indirect = 3
scene.render.resolution_percentage = 100
scene.render.threads_mode = "FIXED"
scene.render.threads = 6
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Medium High Contrast"
scene.world.use_nodes = True
world = scene.world.node_tree
sky = world.nodes.new("ShaderNodeTexEnvironment")
sky.image = bpy.data.images.load(
    str(Path(bpy.utils.system_resource("DATAFILES")) / "studiolights/world/studio.exr")
)
bg = world.nodes.get("Background")
world.links.new(sky.outputs[0], bg.inputs[0])
bg.inputs[1].default_value = 0.37
cam = bpy.data.objects.new("Study camera", bpy.data.cameras.new("Study camera"))
scene.collection.objects.link(cam)
scene.camera = cam
mat_data = {}


def solid(name, c, metal=0.0, rough=0.32):
    m = bpy.data.materials.new(name)
    bs = m.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value = (*c, 1)
    bs.inputs["Metallic"].default_value = metal
    bs.inputs["Roughness"].default_value = rough
    return m


def surface(name):
    m = solid("Open Painter · " + name, (0.1, 0.1, 0.1))
    nt = m.node_tree
    bs = nt.nodes.get("Principled BSDF")
    tex = {}
    for i, k in enumerate(("base_color", "roughness", "metallic", "normal", "ao", "height")):
        node = nt.nodes.new("ShaderNodeTexImage")
        node.location = (-860, 370 - i * 312)
        node.label = k.replace("_", " ").title()
        node.image = bpy.data.images.load(
            str(OUT / "1024" / name / (k + ".png")), check_existing=True
        )
        if k != "base_color":
            node.image.colorspace_settings.name = "Non-Color"
        tex[k] = node.outputs[0]
    for key, slot in (
        ("base_color", "Base Color"),
        ("roughness", "Roughness"),
        ("metallic", "Metallic"),
    ):
        nt.links.new(tex[key], bs.inputs[slot])
    normal = nt.nodes.new("ShaderNodeNormalMap")
    normal.location = (-430, -580)
    nt.links.new(tex["normal"], normal.inputs["Color"])
    nt.links.new(normal.outputs["Normal"], bs.inputs["Normal"])
    mat_data[m] = tex
    return m


lacquer, hide, brass, copper, walnut, glaze = [
    surface(n)
    for n in (
        "black_lacquer",
        "pebble_hide",
        "turned_brass",
        "sea_copper",
        "oiled_walnut",
        "celadon",
    )
]
black = solid("Oxide black", (0.014, 0.015, 0.017), 0.67, 0.26)
rubber = solid("Hard rubber", (0.012, 0.012, 0.013), 0.05, 0.55)
shadow = solid("Internal baffle", (0.002, 0.002, 0.003), 0, 0.82)
nickel = solid("Nickel", (0.56, 0.54, 0.475), 0.97, 0.24)
chrome = solid("Bright bevel", (0.71, 0.73, 0.71), 1, 0.16)
edges = solid("Burnished brass", (0.74, 0.432, 0.137), 0.98, 0.27)
ivory = solid("Warm inlay", (0.87, 0.79, 0.61), 0.08, 0.41)
red = solid("Vermilion", (0.68, 0.043, 0.009), 0.03, 0.35)
dark = solid("Studio sweep", (0.019, 0.021, 0.019), 0, 0.7)
jade = solid("Green coating", (0.008, 0.04, 0.044), 0.78, 0.13)
ember = solid("Amber coating", (0.13, 0.041, 0.007), 0.76, 0.22)
glass = solid("Optical glass", (0.984, 0.995, 1), 0, 0.032)
glass.node_tree.nodes["Principled BSDF"].inputs["Transmission Weight"].default_value = 0.995
glass.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.16


def obj(name, kind, loc):
    o = bpy.data.objects.new(name, kind)
    scene.collection.objects.link(o)
    o.location = loc
    return o


def mesh(name, verts, faces, m, uv=None, smooth=False, bev=0, loc=(0, 0, 0)):
    data = bpy.data.meshes.new(name)
    data.from_pydata(verts, [], faces)
    data.materials.append(m)
    o = obj(name, data, loc)
    if smooth:
        for f in data.polygons:
            f.use_smooth = True
    if uv:
        channel = data.uv_layers.new(name="UVMap")
        channel.data.foreach_set("uv", [t for pair in uv for t in pair])
    if bev > 0:
        b = o.modifiers.new("Edge radius", "BEVEL")
        b.width = bev
        b.segments = 3
        b.harden_normals = True
    return o


def box(loc, dimensions, m, bevel=0.007, angle=0, name="Plate"):
    x, y, z = [a / 2 for a in dimensions]
    v = [(i * x, j * y, k * z) for k in (-1, 1) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    f = [(3, 2, 1, 0), (4, 5, 6, 7)] + [(i, (i + 1) % 4, (i + 1) % 4 + 4, i + 4) for i in range(4)]
    uv = [(0, 0), (1, 0), (1, 1), (0, 1)] * 6
    o = mesh(name, v, f, m, uv, bev=bevel, loc=loc)
    o.rotation_euler.z = angle
    return o


def rotate(o, axis):
    if axis == "Y":
        o.rotation_euler.x = pi / 2
    elif axis == "X":
        o.rotation_euler.y = pi / 2
    return o


def lathe(
    loc,
    profile,
    m,
    axis="Z",
    segments=144,
    bevel=0,
    teeth=0,
    depth=0.005,
    repeat=1,
    closed=True,
    smooth=True,
    name="Turned part",
):
    n = teeth * 4 if teeth else segments
    verts = []
    faces = []
    uv = []
    distance = [0.0]
    for i, (r, z) in enumerate(profile):
        if i:
            distance.append(distance[-1] + hypot(r - profile[i - 1][0], z - profile[i - 1][1]))
    step = len(profile)
    for i in range(n):
        a = 2 * pi * i / n
        delta = depth if teeth and i % 4 in (0, 1) else 0
        for j, (radius, z) in enumerate(profile):
            r = radius - (delta if radius >= max(p[0] for p in profile) - 0.0001 else 0)
            verts.append((r * cos(a), r * sin(a), z))
        for j in range(step if closed else step - 1):
            k = (j + 1) % step
            faces.append(
                (i * step + j, (i + 1) % n * step + j, (i + 1) % n * step + k, i * step + k)
            )
            a0 = repeat * i / n
            a1 = repeat * (i + 1) / n
            v0 = distance[j] / distance[-1]
            v1 = distance[k] / distance[-1]
            if step == 4 and closed:
                # Apply the two wear bands at the ends of the outside wall.
                v0, v1 = ((0.18, 0.83), (0.0, 1.0), (0.04, 0.92), (0.2, 0.8))[j]
            uv.extend(((a0, v0), (a1, v0), (a1, v1), (a0, v1)))
    # Keep the timber grain crossing the base of the bowl. A radial unwrap
    # would pull every fibre into an implausible dark point in its centre.
    if m == walnut:
        uv = [
            (
                0.49 + 0.38 * verts[i][0] + 0.05 * verts[i][2],
                0.5 + 0.29 * verts[i][1] + 0.24 * verts[i][2],
            )
            for f in faces
            for i in f
        ]
    if m == copper:
        for t, f in enumerate(faces):
            if t % 4 in (0, 2):
                uv[4 * t : 4 * t + 4] = [
                    (0.5 + 0.46 * verts[i][0], 0.5 + 0.46 * verts[i][1]) for i in f
                ]
            else:
                for j in range(4):
                    u, v = uv[t * 4 + j]
                    uv[t * 4 + j] = (
                        u,
                        0.5
                        + (v - 0.5)
                        * repeat
                        * abs(profile[1][1] - profile[2][1])
                        / (2 * pi * profile[1][0]),
                    )
    o = mesh(name, verts, faces, m, uv, smooth and not teeth, bevel, loc)
    if closed and step == 4 and not teeth:
        for p in o.data.polygons:
            if p.index % 2 == 0:
                p.use_smooth = False
    return rotate(o, axis)


def ring(loc, r, h, m, inner=0.001, bevel=0.005, axis="Z", **kw):
    return lathe(
        loc, [(inner, -h / 2), (r, -h / 2), (r, h / 2), (inner, h / 2)], m, axis, bevel=bevel, **kw
    )


def body(z, w, d, h, r, m, repeat=3):
    # Rounded die-cast shell with a continuous strip around all four sides.
    ringpts = []
    for i in range(4):
        a = pi * i / 2
        x = math.copysign(w / 2 - r, cos(a + pi / 4))
        y = math.copysign(d / 2 - r, sin(a + pi / 4))
        for j in range(25):
            b = a + j * pi / 48
            ringpts.append((x + r * cos(b), y + r * sin(b)))
    n = len(ringpts)
    verts = [(x, y, z + dz) for dz in (-h / 2, h / 2) for x, y in ringpts]
    lens = [math.dist(p, ringpts[(i + 1) % n]) for i, p in enumerate(ringpts)]
    uv = []
    f = []
    u = 0.3
    for i, length in enumerate(lens):
        j = (i + 1) % n
        f.append((i, j, n + j, n + i))
        t = u + length / sum(lens) * repeat
        uv.extend(((u, 0), (t, 0), (t, 1), (u, 1)))
        u = t
    f.extend((tuple(reversed(range(n))), tuple(range(n, 2 * n))))
    for loop in f[-2:]:
        uv.extend([(verts[i][0] / w + 0.5, verts[i][1] / d + 0.5) for i in loop])
    o = mesh("Body shell", verts, f, m, uv, True, min(0.016, h * 0.28))
    for p in list(o.data.polygons)[-2:]:
        p.use_smooth = False
    return o


def light(loc, energy, color, w, h, target=(0, 0, 0)):
    lamp = bpy.data.lights.new("Strip", "AREA")
    lamp.shape = "RECTANGLE"
    lamp.size = w
    lamp.size_y = h
    lamp.energy = energy
    lamp.color = color
    o = obj("Softbox", lamp, loc)
    o.rotation_euler = (Vector(target) - o.location).to_track_quat("-Z", "Y").to_euler()
    return o


def studio():
    light((-3.9, -3.7, 5.1), 520, (1, 0.87, 0.72), 3.8, 2.9)
    light((2.8, 2.5, 3), 660, (0.62, 0.81, 1), 1.6, 4.5)
    light((4.6, -1.7, 1.1), 260, (1, 0.76, 0.52), 1.1, 3.8)
    light((-4, 1, 0.8), 240, (0.74, 0.92, 1), 0.48, 3)
    light((-0.8, -4, 0.48), 30, (0.84, 0.96, 1), 3.8, 0.54)
    light((0, 0.6, 6), 180, (1, 1, 0.97), 4, 1)


def render(key, pos, target, lens, roll=0, alpha=False, focus=0, width=896, aspect=1, format="PNG"):
    cam.location = pos
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.rotation_euler.rotate_axis("Z", roll)
    cam.data.lens = lens
    cam.data.dof.use_dof = focus > 0
    cam.data.dof.focus_distance = math.dist(pos, target)
    cam.data.dof.aperture_fstop = focus
    if DRAFT:
        width = min(width, 640)
    scene.render.resolution_x = width
    scene.render.resolution_y = int(width * aspect)
    scene.render.film_transparent = alpha
    im = scene.render.image_settings
    im.file_format = format
    im.quality = 95
    im.color_mode = "RGBA" if alpha else "RGB"
    scene.render.filepath = str(
        OUT / (key + {"WEBP": ".webp", "PNG": ".png", "JPEG": ".jpg"}[format])
    )
    bpy.ops.render.render(write_still=True)
    print("STUDY", key, flush=True)


def clear():
    for o in list(scene.objects):
        if o.type != "CAMERA":
            bpy.data.objects.remove(o, do_unlink=True)
    studio()
    scene.view_settings.exposure = -0.82
    bg.inputs[1].default_value = 0.12


def tabletop(m):
    o = box((0, 0, -0.07), (52, 52, 0.14), m, 0.01)
    if o.type == "MESH":
        for loop in o.data.uv_layers.active.data:
            loop.uv = (loop.uv[0] * 21 + 0.54, loop.uv[1] * 21 + 0.55)


def vessel(pos, m, s=1, repeat=3, cup=True):
    profile = [
        (0.002, 0.045),
        (0.44, 0.045),
        (0.51, 0.045),
        (0.55, 0.068),
        (0.64, 0.123),
        (0.73, 0.245),
        (0.772, 0.38),
        (0.796, 0.597),
        (0.829, 0.864),
        (0.851, 1.043),
        (0.862, 1.082),
        (0.861, 1.101),
        (0.851, 1.116),
        (0.828, 1.123),
        (0.807, 1.115),
        (0.796, 1.095),
        (0.795, 1.057),
        (0.773, 0.86),
        (0.728, 0.535),
        (0.699, 0.383),
        (0.656, 0.286),
        (0.61, 0.231),
        (0.51, 0.176),
        (0.401, 0.154),
        (0.2, 0.15),
        (0.002, 0.15),
    ]
    if not cup:
        profile = [
            (0.001, 0.055),
            (0.37, 0.055),
            (0.43, 0.057),
            (0.62, 0.128),
            (0.77, 0.206),
            (0.89, 0.313),
            (0.975, 0.47),
            (1.01, 0.612),
            (1.012, 0.642),
            (1.009, 0.666),
            (0.995, 0.681),
            (0.975, 0.688),
            (0.956, 0.68),
            (0.948, 0.664),
            (0.944, 0.63),
            (0.927, 0.555),
            (0.864, 0.402),
            (0.814, 0.341),
            (0.679, 0.232),
            (0.52, 0.166),
            (0.358, 0.127),
            (0.23, 0.106),
            (0.01, 0.1),
        ]
    profile[0] = (0.00001, profile[0][1])
    profile[-1] = (0.00001, profile[-1][1])
    if cup:
        # Subtle uneven pressure from the potter's hands, mostly on the belly.
        rings = []
        for (r0, z0), (r1, z1) in zip(profile, profile[1:]):
            steps = 1 + int(abs(z1 - z0) * 104)
            for i in range(steps):
                z = z0 + (z1 - z0) * i / steps
                r = r0 + (r1 - r0) * i / steps
                swell = 0.0036 * math.sin(69 * z + 1.32 * math.cos(14 * z)) + 0.0021 * math.cos(
                    39 * z
                )
                rings.append((r + swell * min(1, max(0, (r - 0.49) * 5)), z))
        profile = rings + profile[-1:]
    return lathe(
        pos,
        [(x * s, y * s) for x, y in profile],
        m,
        repeat=repeat,
        closed=False,
        segments=224,
        name="Turned vessel",
    )


def handle(x, y, z, m):
    verts = []
    faces = []
    uv = []
    for i in range(73):
        a = -pi * 0.5 + i * pi / 72
        r = 0.076 + 0.036 * abs(sin(a)) ** 9
        for j in range(32):
            b = j * pi / 16
            verts.append(
                (
                    0.72 + 0.04 * sin(a) + (0.508 + r * cos(b)) * cos(a),
                    r * sin(b),
                    0.589 + (0.33 + r * cos(b)) * sin(a),
                )
            )
            if i == 72:
                continue
            p = i * 32 + j
            q = i * 32 + (j + 1) % 32
            faces.append((p, q, q + 32, p + 32))
            uv.extend(
                (
                    (j / 152, i / 120),
                    ((j + 1) / 152, i / 120),
                    ((j + 1) / 152, (i + 1) / 120),
                    (j / 152, (i + 1) / 120),
                )
            )
    return mesh("Pulled handle", verts, faces, m, uv, True, loc=(x, y, z))


def ceramic():
    clear()
    tabletop(walnut)
    body_clay = solid("Unglazed foot", (0.43, 0.26, 0.14), 0, 0.8)
    ring((0, 0, 0.04), 0.518, 0.08, body_clay, 0.421, 0.014)
    vessel((0, 0, 0.018), glaze, repeat=3)
    handle(0, 0, 0.018, glaze)
    ring((0, 0, 0.028), 0.521, 0.015, body_clay, 0.509, 0.004)
    render("glaze", (2.35, -4.61, 3.61), (0.155, -0.065, 0.55), 80, 0.07, focus=1.7, format=fmt)


def wood():
    clear()
    tabletop(dark)
    ring((0, 0, 0.044), 0.43, 0.088, walnut, 0.32, 0.018, repeat=3)
    vessel((0, 0, 0), walnut, cup=False, repeat=2)
    vessel((-1.69, 1.65, -0.035), walnut, s=0.87, cup=False, repeat=2).rotation_euler.z = 0.55
    render("wood", (2.12, -3.7, 3.64), (0.025, 0.01, 0.36), 76, -0.13, focus=1.9, format=fmt)


def pipe():
    clear()
    tabletop(dark)
    # Matching flanges and relief collars, with a compressed gasket.
    for y in (0, 1.69):
        z = 1.07
        ring((0, y, z), 0.571, 12, copper, axis="X", repeat=1)
        ring((-0.01, y, z), 0.992, 0.089, black, axis="X")
        for sign in (-1, 1):
            a = sign
            ring((a * 0.118, y, z), 1.047, 0.187, copper, 0.535, 0.023, axis="X", repeat=3)
            ring((a * 0.265, y, z), 0.664, 0.142, copper, 0.53, 0.026, axis="X", repeat=2)
            ring((a * 0.349, y, z), 0.624, 0.058, brass, 0.53, 0.013, axis="X", repeat=3)
            for i in range(10):
                t = pi * (i + 0.28) / 5
                yy = y + 0.856 * cos(t)
                zz = z + 0.856 * sin(t)
                ring((a * 0.225, yy, zz), 0.13, 0.037, brass, 0.046, 0.006, axis="X", segments=48)
                ring(
                    (a * 0.303, yy, zz),
                    0.112,
                    0.131,
                    brass if i % 5 == 1 else copper,
                    0.049,
                    0.009,
                    axis="X",
                    segments=6,
                    smooth=False,
                ).rotation_euler.rotate_axis("Z", i * 0.4)
                ring((a * 0.38, yy, zz), 0.056, 0.066, lacquer, axis="X", segments=32)
                for h in range(4):
                    ring(
                        (a * (0.373 + 0.011 * h), yy, zz),
                        0.061,
                        0.007,
                        brass,
                        0.051,
                        0.002,
                        "X",
                        segments=32,
                    )
    render("copper", (2.67, -3.94, 3.62), (0.04, -0.31, 1.33), 87, -0.31, focus=1.2, format=fmt)


fmt = "PNG" if DRAFT else "JPEG"
for key, action in [("glaze", ceramic), ("wood", wood), ("copper", pipe)]:
    if key in VIEWS:
        action()


def label(text, loc, size, m, axis="Y", angle=0, spacing=1.08):
    data = bpy.data.curves.new("Inlay", "FONT")
    data.align_x = "CENTER"
    data.align_y = "CENTER"
    data.body = text
    data.size = size
    data.space_character = spacing
    data.resolution_u = 5
    data.extrude = 0.00055
    data.materials.append(m)
    o = obj("Inlaid lettering", data, loc)
    rotate(o, axis)
    o.rotation_euler.rotate_axis("Z", angle)
    return o


def screw(x, y, z, r, angle, axis="Y"):
    ring((x, y, z), r * 1.22, 0.012, black, bevel=0.003, axis=axis, segments=32)
    v = Vector((x, y, z))
    tip = Vector((0, -1, 0) if axis == "Y" else (0, 0, 1))
    ring(v + tip * 0.009, r, 0.013, nickel, bevel=0.004, axis=axis, segments=40)
    slot = box(
        v + tip * 0.016,
        (r * 1.78, 0.005, r * 0.21) if axis == "Y" else (r * 1.78, r * 0.21, 0.004),
        black,
        0.002,
    )
    if axis == "Y":
        slot.rotation_euler.y = angle
    else:
        slot.rotation_euler.z = angle


def dial(x, y, z, r, values, sign=0):
    for dz, width, height, m, k in (
        (0.019, 1, 0.038, black, 0),
        (0.046, 0.98, 0.018, brass, 0),
        (0.113, 0.96, 0.124, brass, 86),
        (0.181, 0.93, 0.02, nickel, 0),
        (0.197, 0.89, 0.018, lacquer, 0),
        (0.216, 0.47, 0.021, black, 0),
        (0.228, 0.39, 0.012, brass, 0),
    ):
        ring((x, y, z + dz), r * width, height, m, bevel=0.004, teeth=k, depth=0.009, repeat=2)
    for i, val in enumerate(values):
        angle = i * 2 * pi / len(values) + sign
        label(
            val,
            (x + 0.689 * r * cos(angle), y + 0.689 * r * sin(angle), z + 0.208),
            r * (0.167 if len(val) <= 3 else 0.139),
            red if val == "60" else ivory,
            "Z",
            angle - pi / 2,
            0.994,
        )
        box(
            (x + 0.51 * r * cos(angle), y + 0.51 * r * sin(angle), z + 0.207),
            (0.024, 0.005, 0.002),
            ivory,
            0,
            angle,
        )
    screw(x, y, z + 0.236, 0.026, 0.2, "Z")


def finder(x, z, w, h, c):
    for j, (shrink, m) in enumerate(
        ((0, black), (0.026, nickel), (0.043, black), (0.088, shadow), (0.123, c), (0.148, glass))
    ):
        box((x, -0.478 - j * 0.011, z), (w - shrink, 0.042, h - shrink), m, 0.016)
    box((x - 0.025, -0.551, z + 0.009), (w - 0.183, 0.009, h - 0.19), c, 0.004)
    box((x, -0.561, z), (w - 0.154, 0.009, h - 0.15), glass, 0.003)


def front_element(cx, cz):
    # Multi-element optic, iris leaves and light-trap rings.
    iris = solid("Iris blades", (0.084, 0.101, 0.121), 0.37, 0.38)
    iris2 = solid("Iris edge", (0.042, 0.051, 0.059), 0.64, 0.38)
    darkglass = solid("Lens core", (0.003, 0.009, 0.014), 0.57, 0.12)
    for j, (y, r, m) in enumerate(
        (
            (-1.124, 0.452, darkglass),
            (-1.143, 0.396, jade),
            (-1.161, 0.327, ember),
            (-1.23, 0.301, shadow),
        )
    ):
        ring((cx, y, cz), r, 0.019, m, axis="Y", bevel=0.005)
    for i in range(9):
        a = i * 2 * pi / 9
        points = [
            (cx + r * cos(a + b), -1.258 - 0.012 * b, cz + r * sin(a + b))
            for r, b in ((0.155, 0.0), (0.42, -0.68), (0.43, 0.4), (0.155, 0.70))
        ]
        mesh("Aperture blade", points, [(0, 1, 2, 3)], iris if i % 2 == 0 else iris2)
    for j in range(11):
        ring(
            (cx, -1.29 - 0.025 * j, cz),
            0.52,
            0.024,
            jade if j in (0, 4, 9) else black,
            0.315 + 0.0125 * j,
            0.003,
            "Y",
        )
    for base, r, h, m in ((1.37, 0.359, 0.035, glass), (1.49, 0.453, 0.045, glass)):
        profile = [(0.001, -0.027), (r, -0.021), (r, 0)] + [
            (r * cos(t * pi / 48), h * sin(t * pi / 48)) for t in range(1, 25)
        ]
        lathe((cx, -base, cz), profile, m, "Y", closed=False)
    # Optical coating with real Fresnel reflections from the studio lights.
    coating = solid("Coated front lens", (0.687, 0.944, 0.929), 0.015, 0.047)
    bs = coating.node_tree.nodes["Principled BSDF"]
    bs.inputs["Transmission Weight"].default_value = 0.996
    bs.inputs["Specular IOR Level"].default_value = 0.21
    bs.inputs["Coat Weight"].default_value = 0.071
    bs.inputs["Coat Roughness"].default_value = 0.09
    bs.inputs["IOR"].default_value = 1.31
    glass.node_tree.nodes["Principled BSDF"].inputs["IOR"].default_value = 1.32
    bs.inputs["Thin Film Thickness"].default_value = 346
    profile = [(0.001, -0.018), (0.498, -0.018)] + [
        (0.498 * cos(t * pi / 84), 0.132 * sin(t * pi / 84)) for t in range(43)
    ]
    lathe((cx, -1.578, cz), profile, coating, "Y", closed=False)
    for r, y, m in ((0.497, -1.59, jade), (0.495, -1.612, black), (0.502, -1.622, nickel)):
        ring((cx, y, cz), r + 0.01, 0.009, m, r, 0.002, "Y")


def lens(cx, cz):
    # (depth, radius, length, bore, finish, flutes)
    for y, r, h, inside, m, k in (
        (0.499, 0.882, 0.077, 0.3, black, 0),
        (0.551, 0.866, 0.055, 0.3, nickel, 0),
        (0.589, 0.804, 0.026, 0.3, black, 0),
        (0.661, 0.756, 0.133, 0.38, lacquer, 0),
        (0.728, 0.763, 0.019, 0.38, edges, 0),
        (0.82, 0.759, 0.172, 0.38, black, 0),
        (0.923, 0.766, 0.025, 0.39, brass, 0),
        (1.049, 0.777, 0.22, 0.41, lacquer, 0),
        (1.188, 0.796, 0.056, 0.42, black, 0),
        (1.333, 0.795, 0.24, 0.43, black, 127),
        (1.458, 0.798, 0.024, 0.47, black, 0),
        (1.492, 0.786, 0.028, 0.47, brass, 0),
        (1.555, 0.772, 0.095, 0.50, lacquer, 0),
        (1.624, 0.765, 0.052, 0.51, black, 0),
        (1.687, 0.758, 0.096, 0.72, black, 96),
        (1.741, 0.756, 0.021, 0.716, lacquer, 0),
        (1.749, 0.74, 0.011, 0.716, edges, 0),
        (1.666, 0.722, 0.098, 0.574, black, 0),
        (1.674, 0.582, 0.057, 0.541, rubber, 0),
    ):
        ring(
            (cx, -y, cz),
            r,
            h,
            m,
            inside,
            min(0.006, h * 0.24),
            "Y",
            teeth=k,
            depth=0.018,
            repeat=4 if m == lacquer else 2,
        )
    for i in range(7):
        ring((cx, -1.643 - 0.0083 * i, cz), 0.58, 0.0078, black, 0.502 + 0.006 * i, 0.0018, "Y")
    for i in range(5):
        ring((cx, -1.618 - 0.023 * i, cz), 0.724, 0.017, rubber, 0.698, 0.004, "Y")
    for i in range(5):
        a = i * 2 * pi / 5 + 0.37
        screw(cx + 0.821 * cos(a), -0.583, cz + 0.821 * sin(a), 0.022, 1.86 * a)

    def arc(text, r, start):
        for i, c in enumerate(text):
            if c == " ":
                continue
            a = start - 0.079 * (i - (len(text) - 1) * 0.5)
            label(c, (cx + r * cos(a), -1.718, cz + r * sin(a)), 0.075, ivory, "Y", a - pi / 2)

    arc("OP OPTICS   •   ASPHERICAL", 0.644, pi / 2)
    arc("1:1.4 / 50 mm    No.  07942", 0.644, -pi / 2)
    for a in (0, pi):
        ring(
            (cx + 0.634 * cos(a), -1.717, cz + 0.634 * sin(a)),
            0.016,
            0.005,
            red,
            axis="Y",
            segments=20,
        )
    for i, t in enumerate(["0.7", "0.8", "1", "1.2", "1.5", "2", "3", "5", "10", "∞", "ft", "m"]):
        a = 0.20 + i * 0.218
        pt = (cx + 0.779 * cos(a), -1.048, cz + 0.779 * sin(a))
        o = label(t, pt, 0.082, ivory if i < 10 else red, "Z")
        o.rotation_euler.y = pi / 2 - a
        line = box(
            (cx + 0.779 * cos(a), -0.974, cz + 0.779 * sin(a)), (0.008, 0.048, 0.003), ivory, 0.001
        )
        line.rotation_euler.y = pi / 2 - a
    for i in range(17):
        a = pi / 2 + (i - 8) * 0.101
        r = 0.76
        mark = box(
            (cx + r * cos(a), -0.852, cz + r * sin(a)),
            (0.008, 0.108 if i % 2 == 0 else 0.051, 0.005),
            red if i == 8 else ivory,
            0.001,
        )
        mark.rotation_euler.y = pi / 2 - a
    front_element(cx, cz)


def camera_model():
    clear()
    scene.view_settings.exposure = -0.49
    bg.inputs[1].default_value = 0.32
    body(-0.134, 3.58, 0.928, 1.694, 0.344, black)
    body(-0.127, 3.614, 0.953, 1.45, 0.349, hide, repeat=4)
    body(-0.969, 3.65, 0.989, 0.192, 0.382, lacquer, repeat=5)
    body(-0.861, 3.61, 0.968, 0.021, 0.366, brass, repeat=5)
    body(0.603, 3.62, 0.961, 0.04, 0.351, black)
    body(0.864, 3.603, 0.958, 0.494, 0.359, lacquer, repeat=6)
    body(1.112, 3.612, 0.966, 0.043, 0.362, black, repeat=4)
    body(1.139, 3.592, 0.956, 0.022, 0.353, lacquer, repeat=3)
    for s in (-1, 1):
        screw(s * 1.478, -0.476, 0.986, 0.028, s * 0.47)
        screw(s * 1.446, -0.479, 0.666, 0.022, s * 0.32)
        screw(s * 1.351, -0.492, -0.958, 0.026, s * 1.1)
    # Left-hand rangefinder and split-window light meter.
    finder(-1.184, 0.869, 0.529, 0.354, jade)
    finder(-0.565, 0.869, 0.47, 0.307, nickel)
    finder(0.965, 0.866, 0.361, 0.315, jade)
    for i in range(15):
        box((-0.70 + 0.0193 * i, -0.57, 0.87), (0.009, 0.011, 0.139), black, 0.002)
    label("O P   •   3 5", (0.18, -0.482, 1.008), 0.111, ivory)
    label("FIELD", (0.175, -0.482, 0.882), 0.081, ivory)
    dial(
        1.261,
        0.024,
        1.15,
        0.335,
        ["1", "2", "4", "8", "15", "30", "60", "125", "250", "500", "B"],
        -0.3,
    )
    dial(-1.276, 0.018, 1.15, 0.313, ["100", "200", "400", "800", "1600", "A", "25", "50"], 0.32)
    # Hot shoe, film wind lever, shutter release.
    box((-0.03, 0.06, 1.178), (0.645, 0.603, 0.052), black, 0.009)
    box((-0.03, 0.06, 1.208), (0.53, 0.535, 0.027), nickel, 0.008)
    for s in (-1, 1):
        box((-0.03 + s * 0.277, 0.06, 1.24), (0.112, 0.608, 0.073), chrome, 0.013)
        box((-0.03 + s * 0.229, 0.06, 1.279), (0.176, 0.605, 0.029), nickel, 0.009)
        screw(-0.03 + s * 0.139, 0.205, 1.226, 0.024, 0.48, "Z")
    ring((-0.03, 0.045, 1.227), 0.086, 0.017, black)
    ring((-0.03, 0.045, 1.238), 0.046, 0.013, edges)
    box((0.977, 0.27, 1.174), (0.719, 0.149, 0.048), black, 0.018, -0.37)
    for r, z, h, m in (
        (0.191, 1.197, 0.106, black),
        (0.162, 1.254, 0.035, nickel),
        (0.119, 1.289, 0.058, red),
        (0.066, 1.322, 0.013, black),
    ):
        ring((0.633, -0.186, z), r, h, m, bevel=0.009)
    screw(-0.76, -0.281, 1.15, 0.04, 0.16, "Z")
    screw(1.54, -0.216, 1.15, 0.034, -0.66, "Z")
    for s in (-1, 1):
        x = 1.799 * s
        for r, k, m in ((0.097, 0, black), (0.083, 0.037, nickel), (0.071, 0.072, brass)):
            ring((x + s * k, 0, 0.357), r, 0.06, m, axis="X")
        ring((x + s * 0.115, 0, 0.365), 0.102, 0.049, nickel, 0.057, 0.009, "Y")
        screw(s * 1.393, -0.479, -0.756, 0.026, 0.7 * s)
    # Meter selector and release pin.
    for r, y, h, m in (
        (0.145, -0.484, 0.037, lacquer),
        (0.121, -0.508, 0.027, nickel),
        (0.083, -0.544, 0.047, black),
        (0.05, -0.568, 0.014, red),
    ):
        ring((1.228, y, 0.267), r, h, m, axis="Y")
    for x, z in ((-1.032, 0.37), (-1.032, -0.602), (1.157, -0.642)):
        screw(x, -0.479, z, 0.036, x * 5.7)
    lens(0.095, -0.095)
    # A broad reflection crossing the front element.
    light((3.12, -4.74, -2.15), 32, (0.36, 0.73, 1), 1.53, 0.64, (0, -1.3, 0))
    light((-0.29, -4.37, 1.35), 32, (0.44, 0.83, 0.91), 0.3, 1.82, (0, -1.3, 0))


hero_args = ((-3.72, -9.31, 3.44), (-0.061, -0.36, 0.086), 78, -0.108)
if set(VIEWS) & {"hero", "hide", "lacquer", "brass", "maps", "mobile"}:
    camera_model()
    if "hero" in VIEWS:
        render(
            "camera",
            *hero_args,
            alpha=True,
            width=960,
            aspect=1.05,
            format="PNG" if DRAFT else "WEBP",
        )
    if "mobile" in VIEWS:
        render("camera-mobile", *hero_args, alpha=True, width=760, aspect=1.05, format="WEBP")
    if "hide" in VIEWS:
        render(
            "hide",
            (-2.16, -2.49, 0.482),
            (-1.231, -0.477, -0.126),
            60,
            -0.32,
            focus=2.4,
            format=fmt,
        )
    if "lacquer" in VIEWS:
        render(
            "lacquer",
            (-2.68, -2.359, 1.93),
            (-1.088, -0.277, 0.839),
            63,
            0.327,
            focus=2.4,
            format=fmt,
        )
    if "brass" in VIEWS:
        render(
            "brass", (2.02, -1.53, 2.338), (1.157, -0.035, 1.26), 77, -0.54, focus=1.65, format=fmt
        )
    if "maps" in VIEWS:
        # Isolate the three finishes. Leave the lens and hardware in place.
        scene.cycles.samples = 12
        scene.view_settings.exposure = 0
        scene.view_settings.look = "None"
        scene.view_settings.view_transform = "Standard"
        for key in ("base_color", "normal", "roughness", "height", "ao"):
            for material in (hide, lacquer, brass):
                tree = material.node_tree
                output = tree.nodes.get("Material Output")
                src = mat_data[material][key]
                emission = tree.nodes.new("ShaderNodeEmission")
                if key == "height":
                    # Expand a narrow height range for display on small screens.
                    levels = tree.nodes.new("ShaderNodeMapRange")
                    levels.inputs["From Min"].default_value = 0.40
                    levels.inputs["From Max"].default_value = 0.69
                    tree.links.new(src, levels.inputs["Value"])
                    src = levels.outputs[0]
                if key == "ao":
                    # Include contact between pieces as well as texture relief.
                    contact = tree.nodes.new("ShaderNodeAmbientOcclusion")
                    contact.inputs["Distance"].default_value = 0.23
                    contact.samples = 8
                    tree.links.new(src, contact.inputs["Color"])
                    src = contact.outputs["Color"]
                if key != "base_color":
                    gamma = tree.nodes.new("ShaderNodeGamma")
                    gamma.inputs[1].default_value = 2.2
                    tree.links.new(src, gamma.inputs[0])
                    src = gamma.outputs[0]
                tree.links.new(src, emission.inputs[0])
                tree.links.new(emission.outputs[0], output.inputs["Surface"])
            slug = "color" if key == "base_color" else key
            render(
                "camera-" + slug,
                *hero_args,
                alpha=True,
                width=840,
                aspect=1.05,
                format="PNG" if DRAFT else "WEBP",
            )

if "project" in VIEWS:
    # Run separately so channel overrides never make it into the project.
    if len(VIEWS) != 1:
        raise ValueError("Render the project with OP_SHOTS=project alone")
    camera_model()
    cam.location = hero_args[0]
    cam.rotation_euler = (Vector(hero_args[1]) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.rotation_euler.rotate_axis("Z", hero_args[3])
    cam.data.lens = hero_args[2]
    scene.render.resolution_x = 960
    scene.render.resolution_y = 1008
    scene.render.filepath = "//Field Camera.png"
    scene.render.film_transparent = True
    # Package our own artwork only. The portable scene uses the studio lights
    # and a plain background in place of Blender's studio environment.
    world.nodes.remove(sky)
    bg.inputs[0].default_value = (0.37, 0.37, 0.37, 1)
    for m in (hide, lacquer, brass):
        for key, socket in mat_data[m].items():
            image = socket.node.image
            image.pack()
            name = m.name.split(" · ")[-1] + "/" + key + ".png"
            image.name = name
            image.filepath = "//Textures/" + name
            for f in image.packed_files:
                f.filepath = image.filepath
    for o in bpy.context.selected_objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = cam
    for a in bpy.context.screen.areas:
        if a.type == "VIEW_3D":
            a.spaces.active.region_3d.view_perspective = "CAMERA"
    # Drop unused materials and their source images from the other studies.
    bpy.data.orphans_purge(do_recursive=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "Field Camera.blend"), compress=True)
    print("STUDY project", flush=True)


def coupling(stage):
    """Four views under identical light, changing only the copper stack."""
    import sys

    sys.path.insert(0, str(Path.cwd() / "src"))
    from open_painter.studio.artifacts import png
    from open_painter.studio.presets import PRESETS
    from open_painter.studio.recipe import Recipe
    from open_painter.studio.render import render as render_maps

    clear()
    tabletop(dark)
    scene.view_settings.exposure = -0.62
    scene.cycles.samples = 5 if DRAFT else 22
    bg.inputs[1].default_value = 0.31
    accents = PRESETS["sea_copper"]["layers"]
    params = [
        dict(years=0, wear=0, runoff=0, layers=[]),
        dict(years=0.2, wear=0.15, runoff=0, layers=accents[:1]),
        dict(years=1.2, runoff=0.24, layers=accents[:2]),
        {},
    ][stage - 1]
    recipe = Recipe(preset="sea_copper", resolution=1024, **params)
    _, maps = render_maps(recipe, recipe.resolution)
    for key, socket in mat_data[copper].items():
        path = OUT / f"coupling-{stage}-{key}.png"
        png(path, maps[key.upper()], srgb=key == "base_color", bits=16 if key == "height" else 8)
        socket.node.image.filepath = str(path)
        socket.node.image.reload()
    del maps, _
    # Side-view flange, compressed gasket and a threaded socket facing the viewer.
    cx, cz = 0, 1.04

    def collar(y, r, h, m, inner, bevel=0.008, **options):
        return ring((cx, y, cz), r, h, m, inner, bevel, "Y", **options)

    for s in (-1, 1):
        collar(s * 0.349, 1.04, 0.238, copper, 0.36, 0.031, repeat=4)
        collar(s * 0.478, 0.628, 0.095, copper, 0.36, 0.018, repeat=2)
        collar(s * 0.552, 0.557, 0.089, copper, 0.36, 0.015, repeat=2)
        collar(s * 0.622, 0.518, 0.087, copper, 0.36, 0.014, repeat=2)
        collar(s * 0.666, 0.541, 0.054, brass, 0.36, 0.009, repeat=2)
        collar(s * 0.698, 0.522, 0.021, copper, 0.36, 0.006, repeat=2)
        collar(s * 0.504, 0.467, 0.42, brass, 0.36, 0.005)
        for k in range(19):
            collar(s * (0.691 - 0.016 * k), 0.373, 0.011, copper, 0.344, 0.003, repeat=2)
    collar(0, 0.712, 0.51, copper, 0.365, 0.033, repeat=3)
    collar(0, 0.739, 0.111, black, 0.633, 0.012)
    for s in (-1, 1):
        collar(s * 0.115, 0.748, 0.051, copper, 0.6, 0.012, repeat=3)
        collar(s * 0.19, 0.79, 0.094, copper, 0.66, 0.024, repeat=3)
    for i in range(8):
        a = pi / 8 + i * pi / 4
        x = cx + 0.826 * cos(a)
        z = cz + 0.826 * sin(a)
        ring((x, 0, z), 0.061, 1.069, black, axis="Y")
        for s in (-1, 1):
            ring((x, s * 0.484, z), 0.138, 0.039, brass, 0.045, 0.009, "Y", segments=60)
            nut = ring(
                (x, s * 0.554, z), 0.112, 0.116, copper, 0.04, 0.008, "Y", segments=6, smooth=False
            )
            nut.rotation_euler.rotate_axis("Z", i * 0.453)
            ring((x, s * 0.61, z), 0.073, 0.017, brass, 0.06, 0.003, "Y", segments=48)
            ring((x, s * 0.628, z), 0.058, 0.06, copper, 0.001, 0.005, "Y", segments=44)
            for j in range(3):
                ring(
                    (x, s * (0.622 + 0.011 * j), z),
                    0.062,
                    0.008,
                    brass,
                    0.05,
                    0.002,
                    "Y",
                    segments=44,
                )
    render(
        "copper-" + str(stage),
        (-3.65, -5.35, 3.49),
        (0, -0.06, 1.018),
        89,
        -0.07,
        width=840,
        format="PNG" if DRAFT else "WEBP",
    )


for stage in (1, 2, 3, 4):
    if f"copper-{stage}" in VIEWS:
        coupling(stage)
