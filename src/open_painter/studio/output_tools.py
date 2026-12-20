"""Pictures of the textured model, and its exported maps. Files stay under ~/OpenPainter."""

import base64
import math
import secrets
from pathlib import Path

import bpy
import numpy as np

from .scene_tools import set_summary
from .values import ToolError, assign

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
# Sun and fill strengths, the world color, and the sun's direction and softness.
LIGHTING = {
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
    return next(ts for ts in context.scene.open_painter.texture_sets if ts.id == identifier)


def target(session, context):
    if session.current:
        return session.target(context)
    raise ToolError("Choose or create a texture set first")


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
        raise ToolError("Turn on Share previews in Blender and reconnect to share measurements.")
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
    """The one flat picture asked for, as (kind, name), or None for a render of the model."""
    asked = [(key, args[key]) for key in ("map", "baked", "mask_layer") if key in args]
    if len(asked) > 1:
        raise ToolError("Ask for one of map, baked or mask_layer")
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
        identifier = session.resolve(name, document.snapshot(ts))
        layer = next(item for item in ts.layers if item.id == identifier)
        n = min(int(ts.resolution), 2048)
        value = np.asarray(evaluate_masks(ts, layer, n, 0, n, {}, {}), np.float32)
    except ValueError as error:
        raise ToolError(str(error)) from None
    return np.dstack([value] * 3 + [np.ones_like(value)])


def flat_picture(session, ts, kind, name, width):
    """One texture map, seen flat in UV space."""
    pixels = flat_pixels(session, ts, kind, name)
    step = max(1, math.ceil(pixels.shape[0] / width))
    side = pixels.shape[0] // step
    pixels = pixels[: side * step, : side * step]
    pixels = pixels.reshape(side, step, side, step, 4).mean(axis=(1, 3))
    pixels[..., 3] = 1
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
        path = save_picture(
            image, home("Previews"), f"{safe(ts.name)}-{label}-{secrets.token_hex(3)}", scene
        )
    finally:
        bpy.data.images.remove(image)
        bpy.data.scenes.remove(scene)
    return answer(session, path, **{kind: name}, size=side, statistics=statistics)


def bounds(objects):
    corners = np.asarray(
        [obj.matrix_world @ _vector(c) for obj in objects for c in obj.bound_box], np.float64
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
        raise ToolError("Choose or create a texture set first")
    else:
        ts = None
    if flat:
        yield "Drawing the map"
        return flat_picture(session, ts, *flat, args["width"])
    scene = session.require_scene(context)
    hidden = set(args.get("hide", ()))
    unknown = hidden - {obj.name for obj in scene.objects}
    if unknown:
        raise ToolError(f"hide: no object named {sorted(unknown)[0]}")
    shown_objects = [
        obj
        for obj in scene.objects
        if obj.type in {"MESH", "CURVE", "FONT", "SURFACE", "META", "EMPTY"}
        and not obj.hide_render
        and obj.name not in hidden
    ]
    subjects = [obj for obj in shown_objects if obj.type == "MESH"]
    if not subjects:
        raise ToolError("Nothing is visible to render")
    framed = [ref.object for ref in ts.assignments if ref.object in subjects] if ts else []
    low, high = bounds(framed or subjects)
    yield "Rendering"
    stage = Stage(scene, args, shown_objects, low, high)
    try:
        path = stage.render(
            home("Previews") / f"{safe(ts.name if ts else scene.name)}-{secrets.token_hex(3)}.jpg"
        )
    finally:
        stage.close()
    return answer(session, path, size=[args["width"], args["height"]], camera=stage.camera_report)


class Stage:
    """A disposable scene that borrows the artist's objects for one render."""

    def __init__(self, source, args, objects, low, high):
        self.source, self.created = source, []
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

    def light(self, name):
        setup = LIGHTING[name]
        world = bpy.data.worlds.new("OP world")
        self.world = self.scene.world = world
        world.use_nodes = True
        nodes, links = world.node_tree.nodes, world.node_tree.links
        nodes.clear()
        out, back = nodes.new("ShaderNodeOutputWorld"), nodes.new("ShaderNodeBackground")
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
        # The key comes from beside the camera, so every view is lit the same way.
        x, y, z = setup["turn"]
        ahead = _vector((self.view.x, self.view.y, 0))
        ahead = ahead.normalized() if ahead.length > 1e-3 else _vector((0, -1, 0))
        side = _vector((-ahead.y, ahead.x, 0))
        toward = side * x - ahead * y + _vector((0, 0, z))
        for label, strength, direction, soft in (
            ("key", setup["sun"], toward, setup["soft"]),
            ("fill", setup["sun"] * 0.18, -side * x - ahead * y + _vector((0, 0, 0.4)), 1.2),
        ):
            data = bpy.data.lights.new("OP " + label, "SUN")
            data.energy, data.angle = strength, soft
            data.color = (1.0, 0.95, 0.88) if label == "key" else (0.82, 0.9, 1.0)
            obj = self.add("OP " + label, data, "lights")
            obj.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()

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
            getattr(bpy.data, store).remove(data)
        if hasattr(self, "material"):
            bpy.data.materials.remove(self.material)
        bpy.data.scenes.remove(self.scene)
        if hasattr(self, "world"):
            bpy.data.worlds.remove(self.world)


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
                notes.append(f"The maps are complete. The editable material was not saved: {error}")
    except Exception:
        for path in folder.iterdir():
            path.unlink()
        folder.rmdir()
        raise
    finally:
        ts = find(context, identifier)
        for key, value in kept.items():
            if getattr(ts.export, key) != value:
                setattr(ts.export, key, value)
        if ts.resolution != original:
            ts.resolution = original
    return dict(
        status="Exported",
        directory=shown(folder),
        files=[Path(path).name for path in files],
        resolution=int(original if wanted == "SET" else wanted),
        texture_set=set_summary(ts, True),
        **({"note": " ".join(notes)} if notes else {}),
    )
