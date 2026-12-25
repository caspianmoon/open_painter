"""Pictures of the textured model, and its exported maps. Files stay under ~/OpenPainter."""

import base64
import math
import secrets
from contextlib import contextmanager
from pathlib import Path

import bpy
import numpy as np

from .scene_tools import set_summary
from .session import NO_SET
from .values import ToolError, assign, message

ROOT = Path.home() / "OpenPainter"
MAX_PICTURE = 1_400_000
VIEWS = {
    "FRONT": (0, -1, 0.12),
    "BACK": (0, 1, 0.12),
    "LEFT": (-1, 0, 0.12),
    "RIGHT": (1, 0, 0.12),
    "TOP": (0.01, -0.25, 1),
    "FRONT_RIGHT": (0.75, -1, 0.35),
    "FRONT_LEFT": (-0.75, -1, 0.35),
    "BACK_RIGHT": (0.75, 1, 0.35),
    "BACK_LEFT": (-0.75, 1, 0.35),
}
# Sun and fill strengths, the world color, and the sun's direction and softness. An environment
# is a studio light that ships with Blender: it gives metal and gloss something real to reflect.
LIGHTING = {
    "LOOKDEV": dict(
        world=(0.62, 0.66, 0.72),
        ambient=1.0,
        sun=1.5,
        turn=(0.7, -0.6, 1.0),
        soft=0.35,
        environment="studio.exr",
        spin=math.radians(110),
        backdrop=(0.05, 0.052, 0.056),
    ),
    "STUDIO": dict(
        world=(0.62, 0.66, 0.72), ambient=0.55, sun=2.6, turn=(0.6, -0.7, 1.0), soft=0.25
    ),
    "DAYLIGHT": dict(
        world=(0.45, 0.62, 0.95), ambient=0.7, sun=4.2, turn=(0.8, -0.6, 0.9), soft=0.02
    ),
    "OVERCAST": dict(
        world=(0.78, 0.83, 0.9), ambient=1.15, sun=0.5, turn=(0.2, -0.3, 1.0), soft=0.9
    ),
}


LAMP = 10.0  # radiance above which a spot of a studio environment is one of its lamps
SOFTBOX = 0.25  # how wide the one sun is that stands for them, in radians


def refresh(context, ts):
    """Bring the set's images up to date for a picture, through the engine that draws them live.

    Rendering and saving ask the live engine for its result anyway. Evaluating on the CPU first
    would do all the work twice.
    """
    from ..evaluation import shader_preview

    scene, identifier = context.scene, ts.id
    if not shader_preview.requested(ts):
        yield from evaluate(context, ts)
        return
    yield "Drawing the layers"
    for step in range(200_000):
        ts = find(context, identifier)
        shader_preview.tick(scene, ts, ignore_gate=True)
        if not shader_preview.pending_work(scene, ts):
            break
        if step % 8 == 7:
            yield "Drawing the layers"
    try:
        shader_preview.flush(scene, find(context, identifier))
    except RuntimeError as error:
        raise ToolError(f"The layers could not be drawn: {error}") from None
    release()


def evaluate(context, ts):
    """Evaluate the changed channels exactly, as an export does, a few rows per step.

    The channels advance side by side. They read the same noise, maps and masks, and the shared
    cache holds only a few strips of a large texture: one channel after another would compute
    every field again for each channel. For the same reason the cache grows, for this job only,
    to what each strip of the stack reads.
    """
    from ..constants import CHANNELS
    from ..evaluation import memory
    from ..evaluation.evaluator import LayerEvaluator

    identifier = ts.id
    evaluator = LayerEvaluator(context.scene)
    waiting = [channel for channel in CHANNELS if stale(ts, channel)]
    authored = [channel for channel in waiting if written(ts, channel)]
    allowance = memory.shared.allowance
    running = []
    try:
        memory.shared.configure(max(allowance, working_set(ts)))
        running = [evaluator.channel_steps(identifier, channel) for channel in authored]
        finished = object()
        while running:
            share = sum(evaluator.progress.values()) / len(authored)
            yield f"Evaluating the layers ({int(share * 100)}%)"
            running = [steps for steps in running if next(steps, finished) is not finished]
    finally:
        for steps in running:
            steps.close()
        memory.shared.configure(allowance)
    # The channels no layer writes are one flat value. Each image takes 256 MiB at 4K, so they
    # wait until the stack's own maps and masks are gone.
    for channel in waiting:
        if channel not in authored:
            yield "Filling the flat channels"
            for _ in evaluator.channel_steps(identifier, channel):
                yield "Filling the flat channels"
    evaluator.evaluate_texture_set(identifier)
    release()


@contextmanager
def padded_for_picture(scene, objects):
    """CPU-evaluated maps reach into the gaps between UV islands while a picture is taken.

    The live engine and the exporter both pad. The CPU evaluator leaves those texels as the
    stack computes them where there is no surface, and texture filtering pulls that in along
    every island border: the picture would show pale seams that the exported maps do not have.
    The stored maps are the exporter's source, to be padded as the artist chooses there, so
    every texel is put back exactly as it was once the picture is taken.
    """
    from ..evaluation import shader_preview
    from ..evaluation.uv_gutters import donors

    def rows(image):
        pixels = np.empty(image.size[0] * image.size[1] * 4, np.float32)
        image.pixels.foreach_get(pixels)
        return pixels.reshape(-1, 4)

    def store(image, pixels):
        image.pixels.foreach_set(pixels.ravel())
        image.update()

    kept = []
    try:
        for ts in scene.open_painter.texture_sets:
            if shader_preview.requested(ts) or not any(
                ref.object in objects for ref in ts.assignments
            ):
                continue
            side = int(ts.resolution)
            try:
                donor = donors(ts, side).ravel()
            except Exception:  # no mesh with a UV map: nothing to pad
                continue
            gutter = np.flatnonzero(donor >= 0)
            source = donor[gutter]
            for output in ts.outputs:
                image = output.image
                if (
                    not len(gutter)
                    or not image
                    or tuple(image.size) != (side, side)
                    or not written(ts, output.channel)
                ):
                    continue
                pixels = rows(image)
                before = pixels[gutter]
                pixels[gutter] = pixels[source]
                if not np.array_equal(pixels[gutter], before, equal_nan=True):
                    kept.append((image, gutter, before))
                    store(image, pixels)
        yield
    finally:
        for image, gutter, before in kept:
            pixels = rows(image)
            pixels[gutter] = before
            store(image, pixels)


def stale(ts, channel):
    """Whether a channel needs evaluating, without touching its image: resizing one allocates it."""
    output = next((item for item in ts.outputs if item.channel == channel), None)
    side = int(ts.resolution)
    return (
        not output or output.dirty or not output.image or tuple(output.image.size) != (side, side)
    )


def written(ts, channel):
    """Whether any layer of the stack writes a channel."""
    return any(
        prop.channel == channel and prop.enabled
        for layer in ts.layers
        if layer.visible and layer.type != "FOLDER"
        for prop in layer.channels
    )


def working_set(ts):
    """Bytes every strip of a stack may read: decoded maps, surface geometry, triangles, noise."""
    maps = sum(
        16 * entry.image.size[0] * entry.image.size[1] for entry in ts.baked_maps if entry.image
    )
    texels = int(ts.resolution) ** 2
    return maps + texels * (24 + 4) + 256 * 1024 * 1024


def release():
    """Give the live engine's spare textures back before a renderer or exporter needs memory."""
    from ..evaluation.engine import runtime

    if runtime._device is not None:
        runtime._device.trim(0)


def find(context, identifier):
    """The set a job works on, looked up again at every step: the artist goes on meanwhile."""
    for ts in context.scene.open_painter.texture_sets:
        if ts.id == identifier:
            return ts
    raise ToolError(
        "The texture set is gone, or Blender shows another scene now. Return to the paired scene "
        "and call this again."
    )


def target(session, context):
    if session.current:
        return session.target(context)
    raise ToolError(NO_SET)


def home(*parts):
    folder = ROOT.joinpath(*parts)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def shown(path):
    """A path for the reply: relative to the artist's own folder, never absolute."""
    return "~/OpenPainter/" + path.relative_to(ROOT).as_posix()


def safe(name):
    return "".join(c if c.isalnum() or c in "-_" else "-" for c in name).strip("-")[:60] or "set"


# ---- pictures ---------------------------------------------------------------------------


def save_picture(image, folder, name, settings_scene):
    """A JPEG small enough to send. The saved file and the sent bytes are the same."""
    settings = settings_scene.render.image_settings
    settings.file_format, settings.color_mode = "JPEG", "RGB"
    path = folder / f"{name}.jpg"
    for quality in (92, 84, 72, 55):
        settings.quality = quality
        image.save_render(str(path), scene=settings_scene)
        if path.stat().st_size <= MAX_PICTURE:
            break
    return path


def answer(session, path, **details):
    result = dict(status="Rendered", file=shown(path), **details)
    if session.allows("VIEWS"):
        result["image"] = dict(
            mime="image/jpeg", data=base64.b64encode(path.read_bytes()).decode("ascii")
        )
    else:
        result["note"] = "The artist has not shared previews. Ask them to look at the saved file."
    return result


def measure_material(session, context, args):
    from ..analysis.material_check import inspect
    from ..authoring import document

    if not session.allows("VIEWS"):
        raise ToolError(
            "Measurements are read from renders, which the artist did not share. Ask them to "
            "tick See its renders in Blender's Assistant tab and start a new session."
        )
    ts = session.target(context, activate=False)
    layer = session.resolve(args["layer"], document.snapshot(ts)) if "layer" in args else ""
    return inspect(
        ts,
        args["channels"],
        layer_id=layer,
        size=int(args["size"]),
        bounds=args.get("bounds", (0, 0, 1, 1)),
    )


def flat_request(args):
    """The one map asked for, as (kind, name), or None for a render of the textured model."""
    asked = [(key, args[key]) for key in ("map", "baked", "mask_layer", "tag") if key in args]
    if len(asked) > 1:
        raise ToolError("Ask for one of map, baked, mask_layer or tag")
    if not asked and args.get("on_model"):
        raise ToolError("on_model shows a map, baked, mask_layer or tag: name one")
    return asked[0] if asked else None


def flat_pixels(session, ts, kind, name):
    """A finished channel, a baked mesh map or the coverage of one layer's mask."""
    from ..authoring import document
    from ..core import image_manager
    from ..evaluation.mask_eval import evaluate_masks, map_pixels

    if kind == "map":
        return image_manager.pixels(image_manager.output(ts, name).image)
    try:
        if kind == "baked":
            return map_pixels(ts, name, {})
        if kind == "tag":
            value = tag_pixels(ts, name)
            return np.dstack([value] * 3 + [np.ones_like(value)])
        identifier = session.resolve(name, document.snapshot(ts))
        layer = next(item for item in ts.layers if item.id == identifier)
        n = min(int(ts.resolution), 2048)
        value = np.asarray(evaluate_masks(ts, layer, n, 0, n, {}, {}), np.float32)
    except ValueError as error:
        raise ToolError(str(error)) from None
    return np.dstack([value] * 3 + [np.ones_like(value)])


def tag_pixels(ts, name):
    """Where the faces of one tag lie in the set's UV space: 1 on them, 0 elsewhere."""
    from types import SimpleNamespace

    from ..evaluation import mesh_masks
    from .scene_tools import PREFIX

    attribute = PREFIX + name
    if not any(ref.object and attribute in ref.object.data.attributes for ref in ts.assignments):
        raise ToolError(f"No part of this texture set is tagged {name}: tag_parts names them")
    mask = SimpleNamespace(mesh=SimpleNamespace(kind="ATTRIBUTE", attribute=attribute))
    return mesh_masks.raster(ts, mask, min(int(ts.resolution), 2048))


def reduced(pixels, width):
    """The map averaged down to about ``width`` texels a side; returns it with its side."""
    step = max(1, math.ceil(pixels.shape[0] / width))
    side = pixels.shape[0] // step
    pixels = pixels[: side * step, : side * step]
    pixels = pixels.reshape(side, step, side, step, 4).mean(axis=(1, 3))
    pixels[..., 3] = 1
    return pixels, side


def flat_picture(session, ts, kind, name, width):
    """One texture map, seen flat in UV space."""
    pixels, side = reduced(flat_pixels(session, ts, kind, name), width)
    statistics = dict(
        minimum=[round(float(v), 4) for v in pixels[..., :3].min(axis=(0, 1))],
        mean=[round(float(v), 4) for v in pixels[..., :3].mean(axis=(0, 1))],
        maximum=[round(float(v), 4) for v in pixels[..., :3].max(axis=(0, 1))],
    )
    scene = bpy.data.scenes.new("OP map preview")
    image = bpy.data.images.new("OP map preview", side, side, alpha=True, float_buffer=True)
    try:
        color = kind == "map" and name in {"BASE_COLOR", "EMISSION"}
        image.colorspace_settings.name = "Linear Rec.709" if color else "Non-Color"
        # Data channels are written as they are; color goes through the plain sRGB display.
        scene.view_settings.view_transform = "Standard" if color else "Raw"
        image.pixels.foreach_set(np.ascontiguousarray(pixels, np.float32).ravel())
        label = safe(name).lower() if kind != "mask_layer" else "mask"
        if kind == "tag":
            label = "tag-" + label
        path = save_picture(
            image, home("Previews"), f"{safe(ts.name)}-{label}-{secrets.token_hex(3)}", scene
        )
    finally:
        bpy.data.images.remove(image)
        bpy.data.scenes.remove(scene)
    return answer(session, path, **{kind: name}, size=side, statistics=statistics)


def bounds(objects, world=lambda obj: obj.matrix_world):
    corners = np.asarray(
        [world(obj) @ _vector(c) for obj in objects for c in obj.bound_box], np.float64
    )
    return corners.min(axis=0), corners.max(axis=0)


def _vector(values):
    from mathutils import Vector

    return Vector(values)


def render_view(session, context, args):
    """A job: evaluate, then render in a scene of its own. The artist's scene is not changed."""
    flat = flat_request(args)
    if session.current:
        ts = session.target(context)
        identifier = ts.id
        if not flat or flat[0] == "map":
            yield from refresh(context, ts)
            ts = find(context, identifier)
    elif flat:
        raise ToolError(NO_SET)
    else:
        ts = None
    if flat and not args.get("on_model"):
        yield "Drawing the map"
        return flat_picture(session, ts, *flat, args["width"])
    scene = session.require_scene(context)
    shown_objects, left_out, layout = pictured(scene, context.view_layer, ts, args.get("hide", ()))
    subjects = [obj for obj in shown_objects if obj.type == "MESH"]
    if not subjects:
        raise ToolError(
            "Nothing is visible to render"
            + (": the artist's scene hides every mesh, or hide names them all" if left_out else "")
        )
    framed = [ref.object for ref in ts.assignments if ref.object in subjects] if ts else []
    low, high = bounds(framed or subjects, layout.world)
    if flat:
        if not framed:
            raise ToolError("hide names every mesh of this texture set")
        yield "Drawing the map on the model"
        return map_on_model(session, scene, ts, flat, args, list(dict.fromkeys(framed)), low, high)
    yield "Rendering"
    stage = Stage(scene, args, shown_objects, low, high)
    try:
        with padded_for_picture(scene, subjects):
            path = stage.render(
                home("Previews")
                / f"{safe(ts.name if ts else scene.name)}-{secrets.token_hex(3)}.jpg"
            )
    finally:
        stage.close()
    details = dict(size=[args["width"], args["height"]], camera=stage.camera_report)
    if left_out:
        details["left_out"] = left_out
    return answer(session, path, **details)


def pictured(scene, view_layer, ts, hide=()):
    """The objects a picture of the model shows, a count of the meshes it leaves out and why,
    and the layout that was read.

    A picture shows what the artist's scene renders, so the copies of the model that a game
    file keeps hidden in the same place (levels of detail, the high-poly, collision hulls) do
    not cover the textured mesh. The edited set's own meshes always show. The high-poly meshes
    a set is baked from never do: they are a source, not part of the look.
    """
    from .visibility import Layout

    layout = Layout(view_layer)
    names = set(hide)
    unknown = sorted(name for name in names if not layout.known(name))
    if unknown:
        raise ToolError(f"hide: no object or collection named {unknown[0]}")
    named = layout.named(names)
    edited = {ref.object for ref in ts.assignments if ref.object} if ts else set()
    sources = {
        item
        for other in scene.open_painter.texture_sets
        for ref in other.bake.high_objects
        for item in (ref.object, getattr(ref, "cage", None))
        if item is not None
    } - edited
    shown, left_out = [], {}
    for obj in scene.objects:
        if obj.type not in {"MESH", "CURVE", "FONT", "SURFACE", "META", "EMPTY"}:
            continue
        if obj in named:
            reason = "named_in_hide"
        elif obj in edited:
            reason = None
        elif obj in sources:
            reason = "bake_sources"
        elif not layout.renders(obj):
            reason = "hidden_in_scene"
        else:
            reason = None
        if reason is None:
            shown.append(obj)
        elif obj.type == "MESH":
            left_out[reason] = left_out.get(reason, 0) + 1
    return shown, left_out, layout


# Maps that are colours or directions as they stand; the others are single values, and a
# picture of them on the model is lightened so that a black map still shows the model's shape.
COLORS = {"BASE_COLOR", "EMISSION"}
VECTORS = {"NORMAL", "WORLD_NORMAL", "OBJECT_NORMAL", "BEVEL_NORMAL", "POSITION"}
LIFT = 0.14


def into_gutters(ts, pixels):
    """Carry a map into the gaps between the set's UV islands, in place.

    A map drawn on the model is filtered. Along every island border that pulls in the texels
    beside the surface, and a mask, a tag or a CPU-evaluated channel holds nothing there: the
    picture would show a line along each UV seam that the textured model does not have.
    """
    from ..evaluation.uv_gutters import donors

    try:
        donor = donors(ts, pixels.shape[0]).ravel()
    except Exception:  # no mesh with a UV map: nothing to carry
        return
    gutter = np.flatnonzero(donor >= 0)
    texels = pixels.reshape(-1, pixels.shape[-1])
    texels[gutter] = texels[donor[gutter]]


def map_on_model(session, scene, ts, flat, args, objects, low, high):
    """One map as the colour of the set's own meshes, seen from the camera asked for.

    A flat map shows what a mask or a bake holds. On the model it shows where: which part a tag
    names, which edges a mask wears. The meshes are drawn unlit and darken a little where they
    turn away, so that their shape reads; nothing else of the scene is in the picture.
    """
    kind, name = flat
    pixels, side = reduced(flat_pixels(session, ts, kind, name), 2048)
    into_gutters(ts, pixels)
    color = kind == "map" and name in COLORS
    lift = 0.0 if color or name in VECTORS else LIFT
    image = bpy.data.images.new("OP map on model", side, side, alpha=False, float_buffer=True)
    stage = None
    try:
        image.colorspace_settings.name = "Linear Rec.709" if color else "Non-Color"
        image.pixels.foreach_set(np.ascontiguousarray(pixels, np.float32).ravel())
        slots = {}
        for ref in ts.assignments:
            if ref.object in objects:
                slots.setdefault(ref.object, set()).add(ref.slot_index)
        stage = MapStage(
            scene, args, [(obj, slots[obj]) for obj in objects], low, high, ts, image, lift, color
        )
        label = safe(name).lower() if kind != "mask_layer" else "mask"
        path = stage.render(
            home("Previews") / f"{safe(ts.name)}-{label}-on-model-{secrets.token_hex(3)}.jpg"
        )
        camera = stage.camera_report
    finally:
        if stage is not None:
            stage.close()
        bpy.data.images.remove(image)
    note = "Unlit, and darker where the surface turns away from the camera."
    if any(len(slots[obj]) < len(obj.material_slots) for obj in objects):
        note += (
            " Faces in material slots the set does not texture are dark glass: what shows through"
            " them lies behind them."
        )
    if lift:
        note += f" Lightened so that the model shows where the map is black: 0 is drawn at {LIFT}."
    return answer(
        session,
        path,
        **{kind: name},
        on_model=True,
        size=[args["width"], args["height"]],
        camera=camera,
        note=note + " For values, ask for the flat map: it comes with statistics.",
    )


def lamps(image):
    """The lamps of an environment picture as one sun: the way to it, and its light by color.

    A studio picture holds a few small lamps, hundreds of times as bright as the rest, that give
    nearly all of its light. EEVEE would make one sun of them and Cycles would mirror each one in
    the model, so the walnut that looked right in one engine came out pale in the other.
    """
    width, height = image.size
    pixels = np.empty(width * height * image.channels, np.float32)
    image.pixels.foreach_get(pixels)
    color = pixels.reshape(height, width, image.channels)[..., :3]
    around = np.pi - 2 * np.pi * (np.arange(width) + 0.5) / width
    down = (np.pi - np.pi * (np.arange(height) + 0.5) / height)[:, None]
    over = np.maximum(color - LAMP, 0) * (np.sin(down) * 2 * np.pi**2 / (width * height))[..., None]
    weight = over.sum(axis=2)
    ways = (np.sin(down) * np.cos(around), np.sin(down) * np.sin(around), np.cos(down))
    return [float((weight * way).sum()) for way in ways], over.sum(axis=(0, 1))


class Stage:
    """A disposable scene that borrows the artist's objects for one render."""

    def __init__(self, source, args, objects, low, high):
        self.source, self.created = source, []
        try:
            self.build(source, args, objects, low, high)
        except Exception:
            self.close()  # a refused camera or light leaves no scene behind
            raise

    def build(self, source, args, objects, low, high):
        scene = self.scene = bpy.data.scenes.new("OP render stage")
        self.center = (low + high) / 2
        self.corners = np.asarray(
            [
                [x, y, z]
                for x in (low[0], high[0])
                for y in (low[1], high[1])
                for z in (low[2], high[2])
            ]
        )
        self.radius = max(1e-4, float(np.linalg.norm(high - low)) / 2)
        for obj in objects:
            scene.collection.objects.link(obj)
        scene.frame_set(source.frame_current)
        self.camera(args)
        self.light(args["lighting"])
        if args["ground"]:
            self.ground(float(low[2]))
        render = scene.render
        render.resolution_x, render.resolution_y = args["width"], args["height"]
        render.resolution_percentage = 100
        render.film_transparent = False
        if args["engine"] == "CYCLES":
            render.engine = "CYCLES"
            scene.cycles.samples = args["samples"]
            scene.cycles.use_denoising = True
            # The artist's own device. Turning a GPU on here could spend minutes and gigabytes
            # compiling Cycles kernels for one small picture.
            from ..baking import devices

            device, _ = devices.resolve(source, devices.SCENE)
            scene.cycles.device = device
            scene.cycles.denoising_use_gpu = device == "GPU"
        else:
            render.engine = "BLENDER_EEVEE"
            scene.eevee.taa_render_samples = args["samples"]
            scene.eevee.use_raytracing = True
            scene.eevee.use_shadows = True
            # One shadow ray a sample leaves grain in every soft shadow at these sample counts.
            scene.eevee.shadow_ray_count, scene.eevee.shadow_step_count = 4, 16
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Medium High Contrast"

    def add(self, name, data, store):
        obj = bpy.data.objects.new(name, data)
        self.scene.collection.objects.link(obj)
        self.created.append((obj, data, store))
        return obj

    def camera(self, args):
        data = bpy.data.cameras.new("OP camera")
        obj = self.add("OP camera", data, "cameras")
        data.lens = args["lens"]
        aim = _vector(args.get("target", self.center.tolist()))
        if "location" in args:
            place = _vector(args["location"])
        else:
            away = _vector(VIEWS[args["view"]]).normalized()
            place = aim + away * self.distance(aim, away, data.angle, args["width"], args["height"])
        if (place - aim).length < 1e-6:
            raise ToolError("location and target are the same point")
        obj.location = place
        obj.rotation_euler = (aim - place).to_track_quat("-Z", "Y").to_euler()
        data.clip_start = max(1e-4, self.radius * 0.002)
        data.clip_end = (place - aim).length + self.radius * 60
        self.scene.camera = obj
        self.view = (place - aim).normalized()
        self.camera_report = dict(
            location=[round(v, 4) for v in place], target=[round(v, 4) for v in aim]
        )

    def distance(self, aim, away, angle, width, height):
        """How far back the camera stands for the whole box to fill the picture."""
        across = _vector((0, 0, 1)).cross(away).normalized()
        upward = away.cross(across)
        long = math.tan(angle / 2)
        reach_x, reach_y = (long * side / max(width, height) for side in (width, height))
        offsets = self.corners - np.asarray(aim)
        depth = offsets @ np.asarray(away)
        need = np.maximum(
            np.abs(offsets @ np.asarray(across)) / reach_x,
            np.abs(offsets @ np.asarray(upward)) / reach_y,
        )
        return max(float((depth + need * 1.06).max()), self.radius * 1.05)

    def environment(self, setup, nodes, links, out):
        """Light with a studio environment turned to face the camera. False when there is none."""
        from mathutils import Matrix

        folder = bpy.utils.system_resource("DATAFILES")
        if not setup.get("environment") or not folder:
            return False
        path = Path(folder) / "studiolights" / "world" / setup["environment"]
        if not path.is_file():
            return False
        known = {image.as_pointer() for image in bpy.data.images}
        try:
            image = bpy.data.images.load(str(path), check_existing=True)
        except RuntimeError:
            return False
        if image.as_pointer() not in known:
            self.loaded = image
        place, turn = nodes.new("ShaderNodeTexCoord"), nodes.new("ShaderNodeMapping")
        picture = nodes.new("ShaderNodeTexEnvironment")
        picture.image = image
        turn.inputs["Rotation"].default_value[2] = (
            math.atan2(self.view.y, self.view.x) + setup["spin"]
        )
        lit, seen = nodes.new("ShaderNodeBackground"), nodes.new("ShaderNodeBackground")
        lit.inputs["Strength"].default_value = setup["ambient"]
        # The camera sees a plain dark backdrop: the environment lights, it is not the subject.
        seen.inputs["Color"].default_value = (*setup["backdrop"], 1)
        rays, mix = nodes.new("ShaderNodeLightPath"), nodes.new("ShaderNodeMixShader")
        links.new(place.outputs["Generated"], turn.inputs["Vector"])
        links.new(turn.outputs["Vector"], picture.inputs["Vector"])
        # Both engines get the same light: the environment without its lamps, and one sun for them.
        even = nodes.new("ShaderNodeVectorMath")
        even.operation = "MINIMUM"
        even.inputs[1].default_value = (LAMP,) * 3
        links.new(picture.outputs["Color"], even.inputs[0])
        links.new(even.outputs["Vector"], lit.inputs["Color"])
        toward, light = lamps(image)
        self.scene.world.sun_threshold = 0  # EEVEE looks for lamps of its own unless told not to
        if light.max() > 0:
            data = self.sun(
                "OP lamps",
                setup["ambient"] * float(light.max()),
                Matrix.Rotation(-turn.inputs["Rotation"].default_value[2], 3, "Z")
                @ _vector(toward),
                SOFTBOX,
            )
            data.color = light / light.max()
        links.new(rays.outputs["Is Camera Ray"], mix.inputs["Fac"])
        links.new(lit.outputs["Background"], mix.inputs[1])
        links.new(seen.outputs["Background"], mix.inputs[2])
        links.new(mix.outputs["Shader"], out.inputs["Surface"])
        return True

    def light(self, name):
        setup = LIGHTING[name]
        world = bpy.data.worlds.new("OP world")
        self.world = self.scene.world = world
        world.use_nodes = True
        nodes, links = world.node_tree.nodes, world.node_tree.links
        nodes.clear()
        out = nodes.new("ShaderNodeOutputWorld")
        self.fill = 0.18
        if self.environment(setup, nodes, links, out):
            self.fill = 0.0  # the environment is the fill
        else:
            self.sky(setup, nodes, links, out)
        self.suns(setup)

    def sky(self, setup, nodes, links, out):
        back = nodes.new("ShaderNodeBackground")
        # A brighter sky than horizon gives metal something to reflect.
        place, split = nodes.new("ShaderNodeTexCoord"), nodes.new("ShaderNodeSeparateXYZ")
        ramp = nodes.new("ShaderNodeValToRGB")
        sky = setup["world"]
        stops = ramp.color_ramp.elements
        stops[0].position, stops[0].color = 0.42, (*(v * 0.32 for v in (0.9, 0.85, 0.8)), 1)
        stops[1].position, stops[1].color = 1.0, (*sky, 1)
        middle = stops.new(0.52)
        middle.color = (*(min(1, v * 1.25 + 0.12) for v in sky), 1)
        shift = nodes.new("ShaderNodeMapRange")
        shift.inputs["From Min"].default_value = -1
        links.new(place.outputs["Generated"], split.inputs["Vector"])
        links.new(split.outputs["Z"], shift.inputs["Value"])
        links.new(shift.outputs["Result"], ramp.inputs["Fac"])
        links.new(ramp.outputs["Color"], back.inputs["Color"])
        back.inputs["Strength"].default_value = setup["ambient"]
        links.new(back.outputs["Background"], out.inputs["Surface"])

    def suns(self, setup):
        # The key comes from beside the camera, so every view is lit the same way.
        x, y, z = setup["turn"]
        ahead = _vector((self.view.x, self.view.y, 0))
        ahead = ahead.normalized() if ahead.length > 1e-3 else _vector((0, -1, 0))
        side = _vector((-ahead.y, ahead.x, 0))
        toward = side * x - ahead * y + _vector((0, 0, z))
        for label, strength, direction, soft in (
            ("key", setup["sun"], toward, setup["soft"]),
            ("fill", setup["sun"] * self.fill, -side * x - ahead * y + _vector((0, 0, 0.4)), 1.2),
        ):
            if strength:
                data = self.sun("OP " + label, strength, direction, soft)
                data.color = (1.0, 0.95, 0.88) if label == "key" else (0.82, 0.9, 1.0)

    def sun(self, name, strength, toward, wide):
        data = bpy.data.lights.new(name, "SUN")
        data.energy, data.angle = strength, wide
        data.shadow_maximum_resolution = self.texel(data.shadow_maximum_resolution)
        data.use_shadow_jitter = True
        obj = self.add(name, data, "lights")
        obj.rotation_euler = (-toward).to_track_quat("-Z", "Y").to_euler()
        return data

    def texel(self, factory):
        """The smallest shadow texel a light of this stage draws.

        EEVEE draws none smaller than a millimetre unless told: under a hand-sized model that is
        a staircase along every shadow edge.
        """
        return min(factory, self.radius * 2e-4)

    def ground(self, level):
        size = self.radius * 30
        mesh = bpy.data.meshes.new("OP ground")
        corners = [(-size, -size, 0), (size, -size, 0), (size, size, 0), (-size, size, 0)]
        mesh.from_pydata(corners, [], [(0, 1, 2, 3)])
        obj = self.add("OP ground", mesh, "meshes")
        obj.location = (self.center[0], self.center[1], level - self.radius * 1e-4)
        material = self.material = bpy.data.materials.new("OP ground")
        material.use_nodes = True
        shader = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        shader.inputs["Base Color"].default_value = (0.23, 0.235, 0.24, 1)
        shader.inputs["Roughness"].default_value = 0.85
        mesh.materials.append(material)

    def render(self, path):
        settings = self.scene.render.image_settings
        settings.file_format, settings.color_mode, settings.quality = "JPEG", "RGB", 92
        self.scene.render.filepath = str(path)
        self.scene.render.use_file_extension = False
        bpy.ops.render.render(write_still=True, scene=self.scene.name)
        if not path.is_file():
            raise ToolError("Blender did not finish the render")
        if path.stat().st_size > MAX_PICTURE:
            image = bpy.data.images.load(str(path))
            try:
                path = save_picture(image, path.parent, path.stem, self.plain())
            finally:
                bpy.data.images.remove(image)
        return path

    def plain(self):
        """The finished picture is display-ready: save it again without another look."""
        self.scene.view_settings.view_transform = "Standard"
        self.scene.view_settings.look = "None"
        return self.scene

    def close(self):
        for obj, data, store in self.created:
            bpy.data.objects.remove(obj)
            if data is not None:
                getattr(bpy.data, store).remove(data)
        self.created = []
        if hasattr(self, "material"):
            bpy.data.materials.remove(self.material)
            del self.material
        if getattr(self, "scene", None) is not None:
            bpy.data.scenes.remove(self.scene)
            self.scene = None
        if hasattr(self, "world"):
            bpy.data.worlds.remove(self.world)
            del self.world
        if getattr(self, "loaded", None) is not None:
            bpy.data.images.remove(self.loaded)
            self.loaded = None


class MapStage(Stage):
    """The set's meshes with one map as their colour, unlit on a plain backdrop.

    The meshes are copies of the artist's objects that share their mesh data. A copy can carry
    materials of its own in its slots, so neither the artist's objects nor the managed material
    change: the map goes on the slots the set textures, dark glass on the others. Glass, because
    the faces of another slot often stand in front of the set's own: a tube around its fittings,
    a window before an interior. They show where the mesh goes on and hide nothing behind them.
    """

    BACKDROP = (0.11, 0.17, 0.31)
    ELSEWHERE = (0.03, 0.035, 0.05)
    VEIL = 0.5  # how much of ELSEWHERE such a face shows; the rest passes

    def __init__(self, source, args, assigned, low, high, ts, image, lift, color):
        self.ts, self.image, self.lift, self.color, self.paints = ts, image, lift, color, []
        self.assigned = assigned
        super().__init__(source, args, [], low, high)

    def build(self, source, args, objects, low, high):
        super().build(source, dict(args, engine="EEVEE", ground=False), objects, low, high)
        drawn, elsewhere = self.paint(self.image), self.paint(None)
        for original, slots in self.assigned:
            copy = original.copy()
            self.created.append((copy, None, None))
            self.scene.collection.objects.link(copy)
            copy.hide_render = copy.hide_viewport = False  # the set's own meshes always show
            for index, slot in enumerate(copy.material_slots):
                slot.link = "OBJECT"
                slot.material = drawn if index in slots else elsewhere
        scene = self.scene
        scene.eevee.taa_render_samples = 16
        scene.eevee.use_raytracing = scene.eevee.use_shadows = False
        # A colour goes through the plain sRGB display; a value is written as it is.
        scene.view_settings.view_transform = "Standard" if self.color else "Raw"
        scene.view_settings.look = "None"

    def light(self, name):
        """No lights: the meshes emit the map. The backdrop is a blue no map is likely to hold."""
        world = self.world = self.scene.world = bpy.data.worlds.new("OP backdrop")
        world.use_nodes = True
        back = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
        shade = [v**2.2 for v in self.BACKDROP] if self.color else self.BACKDROP
        back.inputs["Color"].default_value = (*shade, 1)
        back.inputs["Strength"].default_value = 1

    def paint(self, image):
        """An unlit material: the map, or the dark glass of faces the set does not texture."""
        material = bpy.data.materials.new("OP map on model")
        self.paints.append(material)
        material.use_nodes = True
        nodes, links = material.node_tree.nodes, material.node_tree.links
        nodes.clear()
        out, glow = nodes.new("ShaderNodeOutputMaterial"), nodes.new("ShaderNodeEmission")
        # Facing is 0 toward the camera and 1 at the silhouette.
        facing, turned = nodes.new("ShaderNodeLayerWeight"), nodes.new("ShaderNodeMath")
        turned.operation = "MULTIPLY_ADD"
        turned.inputs[1].default_value, turned.inputs[2].default_value = -0.5, 1.0
        links.new(facing.outputs["Facing"], turned.inputs[0])
        shaded = nodes.new("ShaderNodeVectorMath")
        shaded.operation = "SCALE"
        links.new(turned.outputs["Value"], shaded.inputs["Scale"])
        if image is None:
            shaded.inputs[0].default_value = self.ELSEWHERE
        else:
            picture = nodes.new("ShaderNodeTexImage")
            picture.image = image
            if getattr(self.ts, "udim_tile", 0):
                # A tile's set reads the UV map it was made from, whichever one the mesh renders
                # with. The picture repeats, so the tile's own square needs no moving.
                source = nodes.new("ShaderNodeUVMap")
                source.uv_map = self.ts.udim_source_uv
                links.new(source.outputs["UV"], picture.inputs["Vector"])
            lifted = nodes.new("ShaderNodeVectorMath")
            lifted.operation = "MULTIPLY_ADD"
            lifted.inputs[1].default_value = (1 - self.lift,) * 3
            lifted.inputs[2].default_value = (self.lift,) * 3
            links.new(picture.outputs["Color"], lifted.inputs[0])
            links.new(lifted.outputs["Vector"], shaded.inputs[0])
        links.new(shaded.outputs["Vector"], glow.inputs["Color"])
        if image is None:
            clear, veil = nodes.new("ShaderNodeBsdfTransparent"), nodes.new("ShaderNodeMixShader")
            veil.inputs["Fac"].default_value = self.VEIL
            links.new(clear.outputs["BSDF"], veil.inputs[1])
            links.new(glow.outputs["Emission"], veil.inputs[2])
            links.new(veil.outputs["Shader"], out.inputs["Surface"])
            # One even layer, whatever the number of such faces behind one another.
            material.surface_render_method = "BLENDED"
            material.use_transparency_overlap = False
        else:
            links.new(glow.outputs["Emission"], out.inputs["Surface"])
        return material

    def close(self):
        super().close()
        for material in self.paints:
            bpy.data.materials.remove(material)
        self.paints = []


# ---- export -------------------------------------------------------------------------------


def export_textures(session, context, args):
    """A job: evaluate at the requested size, then write the maps to a new folder."""
    from ..export import exporter

    ts = target(session, context)
    identifier = ts.id
    settings = ts.export
    kept = {
        prop.identifier: getattr(settings, prop.identifier)
        for prop in settings.bl_rna.properties
        if prop.identifier not in {"rna_type", "name"} and not prop.is_readonly
    }
    original = ts.resolution
    wanted = args["resolution"]
    folder = home("Exports", f"{safe(ts.name)}-{secrets.token_hex(3)}")
    try:
        settings.follow_target = False
        settings.preset = args["preset"]
        assign(
            settings,
            args.get("settings", {}),
            "settings",
            {"resolution", "preset"},
        )
        if wanted != "SET" and int(wanted) > int(original):
            # Evaluate the stack at the full size. Scaling the finished maps would only blur them.
            ts.resolution = wanted
        settings.resolution = wanted
        yield from evaluate(context, ts)
        yield "Writing maps"
        ts = find(context, identifier)
        files = exporter.export(context, ts, ts.export, directory=folder)
        notes = []
        size = int(ts.resolution)
        coarse = {
            entry.kind: int(entry.image.size[0])
            for entry in ts.baked_maps
            if entry.image and int(entry.image.size[0]) < size
        }
        if coarse:
            listed = ", ".join(f"{kind} {width}" for kind, width in sorted(coarse.items()))
            notes.append(
                f"Baked maps are smaller than this {size} px export ({listed}). Thin parts can show "
                f"wear or occlusion from their neighbours in the UV layout. To fix that, set the "
                f"resolution to {size}, bake them again and export."
            )
        if args["editable"]:
            yield "Saving the editable material"
            from ..smart_materials.serializer import save

            material = folder / f"{safe(ts.name)}.openpaintmaterial"
            try:
                files = [*files, save(find(context, identifier), material)]
            except ValueError as error:
                # The maps took minutes. A stack that cannot travel is no reason to drop them.
                material.unlink(missing_ok=True)
                notes.append(
                    f"The maps are complete. The editable material was not saved: {message(error)}"
                )
    except Exception:
        for path in folder.iterdir():
            path.unlink()
        folder.rmdir()
        raise
    finally:
        # The artist may have left the scene, and gets the set back as it was all the same.
        ts = session.found(identifier)
        for key, value in kept.items() if ts else ():
            if getattr(ts.export, key) != value:
                setattr(ts.export, key, value)
        if ts and ts.resolution != original:
            ts.resolution = original
    return dict(
        status="Exported",
        directory=shown(folder),
        files=[Path(path).name for path in files],
        resolution=int(original if wanted == "SET" else wanted),
        texture_set=set_summary(ts, True),
        **({"note": " ".join(notes)} if notes else {}),
    )
