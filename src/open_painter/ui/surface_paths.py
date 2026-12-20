"""Surface path controls for the active vector stroke or mask."""

import bpy

from ..core.layer_stack import active
from ..core.project_manager import require_set
from ..painting import stroke_raster, strokes, surface_path
from .operators import SafeOperator
from .texture_operations import _redraw


def selected(context):
    from .strokes_panel import active_strokes_mask

    project = context.scene.open_painter
    ts = require_set(context)
    if not 0 <= project.active_stroke < len(project.strokes):
        raise ValueError("Select a vector stroke")
    stroke = project.strokes[project.active_stroke]
    layer = active(ts)
    mask = active_strokes_mask(layer)
    keys = {getattr(layer, "stroke_key", ""), getattr(mask, "stroke_key", "")}
    if not stroke.layer_key or stroke.layer_key not in keys or not strokes.permits(stroke, ts):
        raise ValueError("Select a stroke in the active layer or mask")
    if (
        stroke.dab_payload
        or stroke.blend == "SMUDGE"
        or len(strokes.permitted_sets(project, stroke)) > 1
    ):
        raise ValueError("Choose a single-set paint or erase stroke without per-dab overrides")
    return ts, stroke


def definition(stroke):
    if stroke.path_data:
        return surface_path.decode(stroke.path_data)
    samples = stroke_raster.unpack_samples(stroke.samples)
    return dict(points=surface_path.simplify(samples, stroke.radius), **surface_path.DEFAULTS)


class OP_OT_surface_path(SafeOperator, bpy.types.Operator):
    bl_idname = "open_painter.surface_path"
    bl_label = "Surface Path"
    bl_description = (
        "Fit or edit the selected stroke as a surface path. Its material stays editable"
    )
    bl_options = {"UNDO"}

    identifier: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    revision: bpy.props.IntProperty(options={"HIDDEN", "SKIP_SAVE"})
    action: bpy.props.EnumProperty(
        name="Control Points",
        items=[
            ("KEEP", "Keep", ""),
            ("MOVE", "Move Point", ""),
            ("INSERT", "Insert After", ""),
            ("REMOVE", "Remove", ""),
            ("REVERSE", "Reverse Path", ""),
        ],
        options={"SKIP_SAVE"},
    )
    point: bpy.props.IntProperty(name="Point", min=1, default=1, max=512, options={"SKIP_SAVE"})
    location: bpy.props.FloatVectorProperty(name="Position", size=3, subtype="XYZ")
    width: bpy.props.FloatProperty(name="Width Factor", default=1, min=0, max=4)
    cursor: bpy.props.BoolProperty(name="Use 3D Cursor", default=False, options={"SKIP_SAVE"})
    radius: bpy.props.FloatProperty(
        name="Radius", min=0.0001, max=10, subtype="DISTANCE", default=0.05
    )
    curve: bpy.props.EnumProperty(
        name="Curve", items=[("SMOOTH", "Smooth", ""), ("LINEAR", "Linear", "")]
    )
    closed: bpy.props.BoolProperty(name="Closed Loop")
    pattern: bpy.props.EnumProperty(
        name="Pattern",
        items=[("LINE", "Line", ""), ("DASHES", "Stitches", ""), ("DOTS", "Dots", "")],
    )
    pitch: bpy.props.FloatProperty(name="Pitch", default=8, min=2, max=256)
    phase: bpy.props.FloatProperty(name="Phase", default=0, min=0, max=1, subtype="FACTOR")
    duty: bpy.props.FloatProperty(
        name="Stitch Length", default=0.5, min=0.01, max=1, subtype="FACTOR"
    )
    separation: bpy.props.FloatProperty(name="Row Separation", min=0, max=128, soft_max=16)
    offset: bpy.props.FloatProperty(name="Side Offset", min=-64, max=64, soft_min=-16, soft_max=16)
    taper_start: bpy.props.FloatProperty(name="Start Taper", min=0, max=1, subtype="FACTOR")
    taper_end: bpy.props.FloatProperty(name="End Taper", min=0, max=1, subtype="FACTOR")

    def invoke(self, context, event):
        try:
            _, stroke = selected(context)
            self.identifier, self.revision = stroke.id, stroke.revision
            self.radius = stroke.radius
            info = definition(stroke)
            self._points = info.pop("points")
            for name, value in info.items():
                setattr(self, name, value)
            self._index = None
            self.check(context)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=360)

    def check(self, context):
        self.point = min(self.point, len(self._points))
        if self._index != self.point:
            self._index = self.point
            p = self._points[self.point - 1]
            self.location, self.width = p[:3], p[3] if len(p) == 4 else 1.0
            return True
        return False

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "curve", expand=True)
        row = layout.row(align=True)
        row.prop(self, "radius")
        row.prop(self, "closed")
        layout.prop(self, "pattern", expand=True)
        box = layout.box()
        box.label(text="Distances in brush radii")
        if self.pattern != "LINE":
            box.prop(self, "pitch")
            if self.pattern == "DASHES":
                box.prop(self, "duty")
            box.prop(self, "phase")
        box.prop(self, "separation")
        box.prop(self, "offset")
        if not self.closed:
            row = layout.row(align=True)
            row.prop(self, "taper_start")
            row.prop(self, "taper_end")
        box = layout.box()
        box.label(text=f"{len(self._points)} control points")
        box.prop(self, "action", text="")
        if self.action in {"MOVE", "INSERT", "REMOVE"}:
            box.prop(self, "point")
            if self.action != "REMOVE":
                box.prop(self, "cursor")
                if not self.cursor:
                    box.prop(self, "location")
                box.prop(self, "width")

    def run(self, context):
        ts, stroke = selected(context)
        if self.identifier and (stroke.id != self.identifier or stroke.revision != self.revision):
            raise ValueError("The selected stroke changed. Open Surface Path again.")
        points = definition(stroke)["points"]
        if self.point > len(points):
            raise ValueError("Choose an existing control point")
        location = context.scene.cursor.location if self.cursor else self.location
        if self.action == "MOVE":
            points[self.point - 1] = [*location, self.width]
        elif self.action == "INSERT":
            points.insert(self.point, [*location, self.width])
        elif self.action == "REMOVE":
            points.pop(self.point - 1)
        elif self.action == "REVERSE":
            points.reverse()
        settings = {key: getattr(self, key) for key in surface_path.DEFAULTS}
        surface_path.rebuild(stroke, ts, dict(points=points, **settings), self.radius)
        _redraw(context, ts)
