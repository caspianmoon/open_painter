"""Artist controls for an editable finish driven by the selected layer's output."""

import bpy

from ..authoring import commands, document, relief, transactions
from ..core.layer_stack import active
from ..core.project_manager import require_set
from ..evaluation.shader_preview import authoring_batch
from .operators import SafeOperator
from .texture_operations import _redraw


class OP_OT_weather_relief(SafeOperator, bpy.types.Operator):
    bl_idname = "open_painter.weather_relief"
    bl_label = "Weather Relief"
    bl_description = (
        "Publish this layer's output and follow height or normal detail with editable finish layers"
    )
    bl_options = {"UNDO"}

    finish: bpy.props.EnumProperty(
        name="Finish", items=[(k, v[0], "") for k, v in relief.FINISHES.items()]
    )
    radius: bpy.props.FloatProperty(name="Reach (px)", default=3, min=0.5, max=16)
    wear: bpy.props.FloatProperty(name="Exposed Rims", default=0.7, min=0, max=1, subtype="FACTOR")
    deposit: bpy.props.FloatProperty(
        name="Recess Deposits", default=0.5, min=0, max=1, subtype="FACTOR"
    )
    occlusion: bpy.props.FloatProperty(
        name="Contact Shadows", default=0.65, min=0, max=1, subtype="FACTOR"
    )
    fine: bpy.props.FloatProperty(name="Fine Detail", default=0.6, min=0, max=1, subtype="FACTOR")
    breakup: bpy.props.FloatProperty(name="Breakup", default=0.45, min=0, max=1, subtype="FACTOR")
    seed: bpy.props.IntProperty(name="Seed", default=7, min=0, max=1000000)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=340)

    def run(self, context):
        ts = require_set(context)
        transactions.available(ts)
        layer = active(ts)
        if layer is None:
            raise ValueError("Select a layer first")
        before = document.snapshot(ts)
        after, ids = relief.compose(
            before,
            layer.id,
            self.finish,
            self.radius,
            self.wear,
            self.deposit,
            self.occlusion,
            self.fine,
            self.breakup,
            self.seed,
        )
        commands.validate_document(ts, before, after)
        with authoring_batch(ts):
            try:
                document.apply(ts, after)
            except Exception:
                document.apply(ts, before)
                raise
        ts.active_layer = next(i for i, item in enumerate(ts.layers) if item.id == ids["folder"])
        _redraw(context, ts)
