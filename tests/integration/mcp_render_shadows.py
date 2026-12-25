"""The assistant's pictures of a hand-sized model: straight shadows, and one light in both engines.

EEVEE draws no shadow texel under a millimetre unless told. On a model the size of a hand that
leaves a staircase along every shadow edge, which reads as a fault in the texture. A plate with a straight wall on
it leans toward the camera, so the lamps overhead throw the wall's shadow across it, and is
rendered face on, as render_view does it. Along lines that run beside the wall, the wall's
shadow must stay the same.
"""

import faulthandler
import math
import sys
import tempfile
import traceback
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import open_painter
from open_painter.studio import bridge, output_tools, workshop
from open_painter.studio import session as sessions

# The plate is as wide as a pistol cartridge is long: a millimetre is a thirtieth of it.
WIDE = 0.03
PLATE, THICK = WIDE / 2, 0.04 * WIDE  # half the plate's side and its thickness, in metres
# The wall crosses the plate at a slant, so the lamps beside the camera and the ones overhead
# both throw its shadow to one side of it.
WALL = dict(length=0.9 * WIDE, width=0.02 * WIDE, height=0.2 * WIDE, turn=math.radians(-40))
EYE, LENS, SIDE = (
    2 * WIDE,
    50.0,
    640,
)  # the camera's distance from the plate's middle, its lens, the picture
SENSOR = 36.0
STEP = 0.0025 * WIDE  # between two of the lines the picture is read along: about a pixel
LEAN = Matrix.Rotation(math.radians(45), 4, "X")  # the plate faces the camera, half way up
EYE_AT = tuple(LEAN @ Vector((0, 0, EYE)))


class Line:
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)

    def poll(self):
        return []

    def close(self):
        pass


counter = 0


def ok(tool, **args):
    global counter
    counter += 1
    result = bridge.dispatch({"id": f"{counter:032x}", "tool": tool, "args": args})
    if result is None:
        for _ in range(100_000):
            bridge.advance()
            if bridge.job is None:
                break
        result = bridge.connection.sent[-1]["result"]
    assert "error" not in result, (tool, result["error"])
    return result


def fixture():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    bm = bmesh.new()
    plate = bmesh.ops.create_cube(bm, size=1.0)["verts"]
    bmesh.ops.scale(bm, vec=(2 * PLATE, 2 * PLATE, THICK), verts=plate)
    bmesh.ops.translate(bm, vec=(0, 0, THICK / 2), verts=plate)
    wall = bmesh.ops.create_cube(bm, size=1.0)["verts"]
    bmesh.ops.scale(bm, vec=(WALL["length"], WALL["width"], WALL["height"]), verts=wall)
    bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=Matrix.Rotation(WALL["turn"], 3, "Z"), verts=wall)
    bmesh.ops.translate(bm, vec=(0, 0, THICK + WALL["height"] / 2), verts=wall)
    mesh = bpy.data.meshes.new("Plate")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("Plate", mesh)
    obj.matrix_world = LEAN
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.context.view_layer.update()
    return obj


def picture(result):
    """The saved picture's luminance, bottom row first."""
    path = output_tools.ROOT / result["file"].removeprefix("~/OpenPainter/")
    image = bpy.data.images.load(str(path))
    try:
        width, height = image.size
        pixels = np.empty(width * height * 4, np.float32)
        image.pixels.foreach_get(pixels)
    finally:
        bpy.data.images.remove(image)
    return pixels.reshape(height, width, 4)[..., :3].mean(axis=2)


def beside_wall(luma):
    """The picture read along lines beside the wall, on the plate: one row a line.

    A line lies ``away`` metres from the wall's middle plane, on either side, and covers the
    middle of the wall's length: the shadow of the wall's ends stays out of it.
    """
    place, aim = Vector(EYE_AT), Vector((0, 0, 0))
    turn = (aim - place).to_track_quat("-Z", "Y")
    right, up, back = (turn @ Vector(axis) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
    lean = LEAN.to_3x3()
    along = lean @ Vector((math.cos(WALL["turn"]), math.sin(WALL["turn"]), 0))
    across = lean @ Vector((-math.sin(WALL["turn"]), math.cos(WALL["turn"]), 0))
    surface = lean @ Vector((0, 0, THICK))
    steps = np.linspace(-0.2 * WALL["length"], 0.2 * WALL["length"], 120)
    # From clear of the wall's own side, which the camera sees at a slant.
    reach = np.arange(0.035 * WIDE, 0.8 * PLATE, STEP)
    lines = []
    for away in np.concatenate((-reach[::-1], reach)):
        row = []
        for step in steps:
            point = along * step + across * away + surface - place
            depth = -point.dot(back)
            x = (0.5 + point.dot(right) / depth * LENS / SENSOR) * SIDE - 0.5
            y = (0.5 + point.dot(up) / depth * LENS / SENSOR) * SIDE - 0.5
            left, bottom = int(math.floor(x)), int(math.floor(y))
            fx, fy = x - left, y - bottom
            patch = luma[bottom : bottom + 2, left : left + 2]
            row.append(
                patch[0, 0] * (1 - fx) * (1 - fy)
                + patch[0, 1] * fx * (1 - fy)
                + patch[1, 0] * (1 - fx) * fy
                + patch[1, 1] * fx * fy
            )
        lines.append(row)
    return np.asarray(lines)


def shadow(lighting):
    """The wall's shadow in a picture: how much it changes along the wall and how steep its
    edge is, both against how dark it is, and how dark it is."""
    shot = ok(
        "render_view",
        location=list(EYE_AT),
        target=[0, 0, 0],
        lens=LENS,
        width=SIDE,
        height=SIDE,
        lighting=lighting,
    )
    lines = beside_wall(picture(shot))
    across = lines.mean(axis=1)
    depth = float(across.max() - across.min())
    # The side of the wall its shadow falls on, read from the wall outward.
    half = len(across) // 2
    shaded = across[:half][::-1] if across[:half].mean() < across[half:].mean() else across[half:]
    wobble = float(lines.std(axis=1).max()) / max(depth, 1e-6)
    steep = float(np.abs(np.diff(shaded)).max()) / max(depth, 1e-6)
    print(
        f"RENDER_SHADOWS {lighting} wobble {wobble:.4f} steep {steep:.4f} depth {depth:.4f}",
        flush=True,
    )
    assert depth > 0.04, (lighting, depth)
    return wobble, steep


def squares(engine):
    """A small picture as the mean of its squares: the light is compared, not the grain or an edge."""
    luma = picture(ok(
        "render_view", location=list(EYE_AT), target=[0, 0, 0], lens=LENS, width=SIDE // 4,
        height=SIDE // 4, samples=16, engine=engine,
    ))  # fmt: skip
    return luma.reshape(SIDE // 32, 8, SIDE // 32, 8).mean(axis=(1, 3))


def apart(one, other):
    """How far two pictures are from each other, as a share of the full range."""
    return float(np.abs(one - other).mean())


def one_lamp(folder):
    """An environment picture with a dim sky and a single small lamp to one side of it."""
    pixels = np.full((128, 256, 4), 0.3, np.float32)
    pixels[80:84, 120:124] = 700
    image = bpy.data.images.new("One lamp", 256, 128, float_buffer=True, is_data=True)
    image.pixels.foreach_set(pixels.ravel())
    image.filepath_raw, image.file_format = str(Path(folder) / "one_lamp.exr"), "OPEN_EXR"
    image.save()
    bpy.data.images.remove(image)
    return str(Path(folder) / "one_lamp.exr")


def lamp(folder):
    """How far the sun that stands for a lamp of the environment is from the lamp itself."""
    studio, bright = output_tools.LIGHTING["LOOKDEV"], output_tools.LAMP
    kept = studio["environment"]
    studio["environment"] = one_lamp(folder)
    try:
        sun = squares("CYCLES")
        output_tools.LAMP = 1e9  # nothing is taken out of the picture: its own lamp gives the light
        return apart(sun, squares("CYCLES"))
    finally:
        studio["environment"], output_tools.LAMP = kept, bright


def main():
    open_painter.register()
    fixture()
    with tempfile.TemporaryDirectory() as folder:
        output_tools.ROOT = workshop.OUTPUT = Path(folder)
        bridge.connection = Line()
        bridge.session = sessions.Session(bpy.context, ())
        bridge.expires = bridge.ends = float("inf")
        bridge.session.grants = {"SET", "SCENE", "VIEWS"}
        try:
            ok(
                "create_texture_set",
                name="Plate",
                resolution="512",
                objects=[{"name": "Plate"}],
                unwrap=True,
            )
            # A studio softbox: the shadow is the same all along the wall, without steps or
            # grain, and its edge is soft. As Blender leaves the environment's sun, the edge
            # is a staircase (wobble 0.064); with one shadow ray a sample it is grain (0.053);
            # as a point the sun cuts a hard edge (steep 0.14).
            wobble, steep = shadow("LOOKDEV")
            assert wobble < 0.04 and steep < 0.085, (wobble, steep)
            # The key light of a studio: with millimetre texels its edge ripples (0.045).
            wobble, steep = shadow("STUDIO")
            assert wobble < 0.032, wobble
            # The sun: a crisp edge. Millimetre texels blur it (steep 0.07), and without
            # jitter it is a staircase a pixel high (wobble 0.093).
            wobble, steep = shadow("DAYLIGHT")
            assert wobble < 0.065 and steep > 0.14, (wobble, steep)
            # A studio environment's lamps are small and very bright. EEVEE makes one sun of
            # them, Cycles mirrors each: dark wood came out pale in Cycles alone (0.19 apart).
            engines = apart(squares("EEVEE"), squares("CYCLES"))
            # That sun shines from where the lamps are, as strong as they do. Of several it can
            # only be their middle, so it is measured against a single one.
            alone = lamp(folder)
            print(f"RENDER_LIGHT engines {engines:.4f} apart, lamp {alone:.4f}", flush=True)
            assert engines < 0.05 and alone < 0.02, (engines, alone)
        finally:
            bridge.disconnect()
    print("MCP_RENDER_SHADOWS_PASS", flush=True)


if __name__ == "__main__":
    faulthandler.dump_traceback_later(1200, exit=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
