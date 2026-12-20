"""Viewport control cage. Geometry and brush settings are committed only on Enter."""

import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from ..evaluation import shader_preview
from ..painting import gesture, strokes, surface_path
from .surface_paths import definition, selected
from .vector_brush import OP_OT_vector_brush, ViewProjector, material_destination

_running = None


def interrupt():
    if _running:
        _running.finish()


class PathDraft:
    """A pending edit. Hold IDs and detached points, never mutable layer handles."""

    def __init__(self, scene, ts, layer, mask, projector, stroke=None):
        project = scene.open_painter
        settings = project.vector_brush
        scope = gesture.Scope.of(project, ts)
        self.rays = gesture.Gesture(
            scene,
            ts,
            layer,
            settings,
            scope,
            projector,
            key=mask.stroke_key if mask else "",
            mask_id=mask.id if mask else "",
            preview=False,
        )
        self.geometry = gesture.geometry_signature(scope, project)
        self.brush = gesture.brush_snapshot(settings)
        self.stroke = (stroke.id, stroke.revision) if stroke else None
        self.radius = stroke.radius if stroke else self.brush.radius
        self.settings = definition(stroke) if stroke else dict(points=[], **surface_path.DEFAULTS)
        self.points = self.settings["points"]
        if stroke is None and (
            self.brush.blend == "SMUDGE" or (not mask and not self.brush.channels)
        ):
            raise ValueError("Choose Paint or Erase and enable at least one channel.")
        if stroke is not None and stroke.layer_key != (
            mask.stroke_key if mask else layer.stroke_key
        ):
            raise ValueError("Select the destination that owns this path.")

    def place(self, xy, index=None, insert=False):
        hit = self.rays.hit(xy)
        if not hit:
            return False
        point = list(hit[0])
        if index is not None and not insert:
            self.points[index][:3] = point
        else:
            if len(self.points) >= surface_path.MAX_POINTS:
                raise ValueError("The path has 512 points. Finish it and start another.")
            if not self.points and self.brush.radius_mode == "SCREEN" and not self.stroke:
                size = self.rays.projector.world_per_pixel(xy, hit[0]) * self.brush.screen_radius
                self.radius = min(10.0, max(0.0001, size))
            self.points.insert(len(self.points) if index is None else index, point)
        return True

    def commit(self, scene):
        ts, layer, mask, reason = self.rays.target()
        project = scene.open_painter
        if reason or self.rays.scene != scene:
            raise ValueError(reason or "The scene changed.")
        if gesture.geometry_signature(self.rays.scope, project) != self.geometry:
            raise ValueError("The assigned surface changed. Start a new path.")
        if self.stroke:
            stroke = next((s for s in project.strokes if (s.id, s.revision) == self.stroke), None)
            if not stroke or stroke.layer_key != (mask.stroke_key if mask else layer.stroke_key):
                raise ValueError("The selected stroke changed. Start a new path.")
            surface_path.rebuild(stroke, ts, self.settings, self.radius)
        else:
            samples, anchors, _ = surface_path.build(
                radius=self.radius, nearest=surface_path.surface(ts), **self.settings
            )
            self.brush.radius, self.brush.reach, self.brush.projection = (
                self.radius,
                "SURFACE",
                "SURFACE",
            )
            if mask and mask.stroke_key != self.rays.key:
                raise ValueError("The mask destination changed.")
            if mask and not self.brush.channels:
                self.brush.channels = {"BASE_COLOR"}
            stroke = strokes.record(
                project,
                ts,
                layer,
                samples,
                self.brush,
                universal=False,
                key=self.rays.key,
                anchors=anchors,
            )
            stroke.path_data = surface_path.data(self.points, self.settings)
            stroke.name = f"Path {len(project.strokes)}"
            project.active_stroke = len(project.strokes) - 1
        if shader_preview.requested(ts):
            # A preview failure cannot turn an already committed stroke into
            # another pending edit (a second Enter would paint it twice).
            try:
                shader_preview.ensure(scene, ts)
            except Exception:
                from ..utils.logging import logger

                logger.exception("Could not flush the surface path preview before undo")
        return stroke


class OP_OT_draw_path(bpy.types.Operator):
    bl_idname = "open_painter.draw_path"
    bl_label = "Draw Surface Path"
    bl_description = (
        "Click to add points on this set, drag to reposition, Enter to commit or Esc to discard"
    )
    bl_options = {"UNDO", "BLOCKING"}
    edit: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})
    mask: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return (
            context.area is not None
            and context.area.type == "VIEW_3D"
            and not _running
            and OP_OT_vector_brush._active is None
        )

    def invoke(self, context, event):
        global _running
        ts, layer, mask, reason = material_destination(context, self.mask)
        if reason:
            self.report({"WARNING"}, reason)
            return {"CANCELLED"}
        self._area = context.area
        self._region = next(r for r in self._area.regions if r.type == "WINDOW")
        self._view = context.space_data.region_3d
        projector = ViewProjector(self._region, self._view)
        try:
            stroke = selected(context)[1] if self.edit else None
            self._draft = PathDraft(context.scene, ts, layer, mask, projector, stroke)
        except ValueError as error:
            self.report({"WARNING"}, str(error))
            return {"CANCELLED"}
        self._drag = None
        self._handler = bpy.types.SpaceView3D.draw_handler_add(
            self.draw_cage, (), "WINDOW", "POST_PIXEL"
        )
        _running = self
        self.status()
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def status(self):
        cfg = self._draft.settings
        style = cfg["curve"].title() + " · " + cfg["pattern"].title()
        if cfg["closed"]:
            style += " · Closed"
        self._area.header_text_set(
            f"{style}   Click / drag · Shift insert · X remove · C loop · S curve · D pattern · Enter apply · Esc cancel"
        )
        self._area.tag_redraw()

    def finish(self):
        global _running
        if _running is self:
            _running = None
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self._handler, "WINDOW")
                self._area.header_text_set(None)
                self._area.tag_redraw()
            except (ReferenceError, ValueError, AttributeError):
                pass

    def cancel(self, context):
        self.finish()

    def projected(self):
        return [
            location_3d_to_region_2d(self._region, self._view, Vector(p[:3]))
            for p in self._draft.points
        ]

    def segments(self, coords):
        count = len(coords)
        for i in range(count if self._draft.settings["closed"] and count > 2 else count - 1):
            a, b = coords[i], coords[(i + 1) % count]
            if a is not None and b is not None:
                yield i, a, b

    def draw_cage(self):
        if bpy.context.region != self._region or not self._draft.points:
            return
        coords = self.projected()
        lines = [v for _, a, b in self.segments(coords) for v in (a, b)]
        marks = []
        for p in coords:
            if p is None:
                continue
            x, y = p
            corners = [(x - 4, y), (x, y + 4), (x + 4, y), (x, y - 4)]
            marks.extend(corners[i] for i in (0, 1, 2, 2, 3, 0))
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        for mode, pts, color in (
            ("LINES", lines, (1.0, 0.65, 0.08, 1.0)),
            ("TRIS", marks, (1.0, 0.94, 0.56, 1.0)),
        ):
            if pts:
                batch = batch_for_shader(shader, mode, {"pos": [(p[0], p[1], 0.0) for p in pts]})
                shader.bind()
                shader.uniform_float("color", color)
                batch.draw(shader)

    def modal(self, context, event):
        if _running is not self:
            return {"CANCELLED"}
        try:
            return self.handle(context, event)
        except Exception as error:
            self.finish()
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}

    def handle(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE"} or context.area != self._area:
            self.finish()
            return {"CANCELLED"}
        if (
            event.type
            in {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "TRACKPADPAN", "TRACKPADZOOM"}
            or event.alt
        ):
            return {"PASS_THROUGH"}
        draft = self._draft
        cfg = draft.settings
        xy = (event.mouse_x, event.mouse_y)
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            self._drag = None
        elif self._drag is not None and event.type == "MOUSEMOVE":
            draft.place(xy, self._drag)
        elif event.value != "PRESS":
            return {"RUNNING_MODAL"}
        elif event.type in {"RET", "NUMPAD_ENTER"}:
            ts, layer, mask, reason = material_destination(context, self.mask)
            if reason or (ts.id, layer.id, mask.id if mask else "") != (
                draft.rays.ts_id,
                draft.rays.layer_id,
                draft.rays.mask_id,
            ):
                self.finish()
                self.report({"WARNING"}, "Selection changed. Path discarded.")
                return {"CANCELLED"}
            try:
                draft.commit(context.scene)
            except ValueError as error:
                self.report({"WARNING"}, str(error))
                return {"RUNNING_MODAL"}
            self.finish()
            return {"FINISHED"}
        elif event.type == "D":
            patterns = ("LINE", "DASHES", "DOTS")
            cfg["pattern"] = patterns[(patterns.index(cfg["pattern"]) + 1) % 3]
        elif event.type == "C":
            cfg["closed"] = not cfg["closed"]
        elif event.type == "S":
            cfg["curve"] = "SMOOTH" if cfg["curve"] == "LINEAR" else "LINEAR"
        elif event.type == "BACK_SPACE" and draft.points:
            draft.points.pop()
            self._drag = None
        elif event.type in {"X", "DEL", "LEFTMOUSE"}:
            local = Vector((xy[0] - self._region.x, xy[1] - self._region.y))
            coords = self.projected()
            near = (
                min(((p - local).length, i) for i, p in enumerate(coords) if p is not None)
                if any(p is not None for p in coords)
                else (1e6, None)
            )
            self._drag = None
            if event.type != "LEFTMOUSE":
                if near[0] < 15:
                    draft.points.pop(near[1])
            elif near[0] < 12 and not event.shift:
                self._drag = near[1]
            elif event.shift and len(coords) >= 2:

                def distance(a, b):
                    v = b - a
                    t = min(1.0, max(0.0, (local - a).dot(v) / max(1e-6, v.length_squared)))
                    return (a + v * t - local).length

                _, index = min(
                    ((distance(a, b), i + 1) for i, a, b in self.segments(coords)),
                    default=(0, len(coords)),
                )
                if draft.place(xy, index, insert=True):
                    self._drag = index
            elif draft.place(xy):
                self._drag = len(draft.points) - 1
        self.status()
        return {"RUNNING_MODAL"}
