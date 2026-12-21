"""Artist-facing controls for local material production and optional pairing."""

import copy
from textwrap import wrap

import bpy

from ..core.project_manager import active_set
from ..studio import bridge, workshop
from ..studio.presets import LABELS, PRESETS
from ..studio.recipe import MASKS
from .native import PainterPanel


def preset_changed(self, context):
    preset = PRESETS[self.preset]
    self.seed = preset["seed"]
    self.years = preset.get("years", 0)
    self.wear = preset.get("wear", 0.45)
    self.height_distance = preset.get("height_distance", 0.012)
    self.runoff = preset.get("runoff", 0)
    self.peeling = preset.get("peeling", 0.25)


class OP_WorkshopSettings(bpy.types.PropertyGroup):
    preset: bpy.props.EnumProperty(
        name="Finish",
        items=[(k, label, "") for k, label in zip(PRESETS, LABELS)],
        update=preset_changed,
    )
    seed: bpy.props.IntProperty(name="Seed", min=0, default=448)
    years: bpy.props.FloatProperty(name="Years", min=0, max=120, soft_max=30, default=6)
    wear: bpy.props.FloatProperty(name="Abrasion", min=0, max=1, default=0.45)
    runoff: bpy.props.FloatProperty(name="Rain wash", min=0, max=1, default=0.82)
    peeling: bpy.props.FloatProperty(name="Raised chips", min=0, max=1, default=0.78)
    resolution: bpy.props.EnumProperty(
        name="Size", items=[(str(i), str(i), "") for i in (256, 512, 1024)], default="512"
    )
    height_distance: bpy.props.FloatProperty(
        name="Relief depth",
        min=0,
        max=0.08,
        default=0.012,
        precision=5,
        step=0.01,
        description="Height range in metres for a one-metre tile. Zero gives a flat normal map",
    )
    mesh_wear: bpy.props.BoolProperty(name="Use baked edges and dirt")
    overlay: bpy.props.EnumProperty(
        name="Accent",
        items=[("none", "None", "")] + [(k, k.replace("_", " ").title(), "") for k in MASKS[1:]],
    )
    color: bpy.props.FloatVectorProperty(
        name="Tint", subtype="COLOR_GAMMA", size=3, default=(1, 0.72, 0.34), min=0, max=1
    )
    metallic: bpy.props.FloatProperty(name="Metallic", min=0, max=1, default=0.8)
    roughness: bpy.props.FloatProperty(name="Roughness", min=0, max=1, default=0.27)
    opacity: bpy.props.FloatProperty(name="Opacity", min=0, max=1, default=0.85)
    repeats: bpy.props.IntProperty(name="Repeats", min=1, max=48, default=9)
    direction: bpy.props.EnumProperty(
        name="Flow",
        items=[(k, k.title(), "") for k in ("vertical", "horizontal", "rising", "falling")],
    )
    gate: bpy.props.EnumProperty(
        name="Placement",
        items=[("all", "Everywhere", ""), ("above", "Peaks", ""), ("below", "Recesses", "")],
    )
    level: bpy.props.FloatProperty(name="Height level", min=0, max=1, default=0.5)
    allow: bpy.props.BoolProperty(
        name="Allow edits to this set",
        options={"SKIP_SAVE"},
        description="The assistant can change this texture set's layers, masks and decals. "
        "Your painted and locked layers stay as they are",
    )
    setup: bpy.props.BoolProperty(
        name="Allow scene setup",
        options={"SKIP_SAVE"},
        description="The assistant can also create texture sets on your meshes, name their parts, "
        "bake maps and add geometry effects",
    )
    share: bpy.props.BoolProperty(
        name="Share previews",
        options={"SKIP_SAVE"},
        description="Send the pictures the assistant renders through the MCP relay so it can see "
        "its work. When off, they are only saved on this computer",
    )


def recipe(s):
    data = copy.deepcopy(PRESETS[s.preset])
    data.update(
        preset=s.preset,
        seed=s.seed,
        years=s.years,
        wear=s.wear,
        height_distance=s.height_distance,
        runoff=s.runoff,
        peeling=s.peeling,
        resolution=int(s.resolution),
        mesh_wear=s.mesh_wear,
    )
    if s.overlay != "none":
        data["layers"].append(
            dict(
                name=s.overlay.replace("_", " ").title() + " accent",
                mask=s.overlay,
                color="#" + "".join(f"{round(c * 255):02x}" for c in s.color),
                repeats=s.repeats,
                metallic=s.metallic,
                roughness=s.roughness,
                opacity=s.opacity,
                direction=s.direction,
                height_gate=s.gate,
                level=s.level,
            )
        )
    return data


class OP_OT_workshop_pair(bpy.types.Operator):
    bl_idname = "open_painter.workshop_pair"
    bl_label = "Open Painter MCP"
    action: bpy.props.EnumProperty(
        items=[(k, k.title(), "") for k in ("CONNECT", "DISCONNECT", "TOKEN", "CONFIG", "OUTPUT")]
    )

    def execute(self, context):
        wm = context.window_manager
        try:
            if self.action == "CONNECT":
                choices = wm.open_painter_workshop
                bridge.connect(context, choices.allow, choices.setup, choices.share)
                choices.allow = choices.setup = choices.share = False
            elif self.action == "DISCONNECT":
                bridge.disconnect()
            elif self.action == "OUTPUT" and workshop.latest:
                bpy.ops.wm.path_open(filepath=str(workshop.latest))
            elif bridge.token:
                wm.clipboard = bridge.config() if self.action == "CONFIG" else bridge.token
                self.report({"INFO"}, "Copied private session credential")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class OP_OT_workshop_generate(bpy.types.Operator):
    bl_idname = "open_painter.workshop_generate"
    bl_label = "Create Workshop Material"
    bl_options = {"UNDO"}
    action: bpy.props.EnumProperty(items=[(k, k.title(), "") for k in ("PREVIEW", "SAVE", "APPLY")])

    def execute(self, context):
        data = recipe(context.window_manager.open_painter_workshop)
        try:
            if self.action == "PREVIEW":
                workshop.run(context, "preview_texture", {"recipe": data})
            else:
                workshop.run(
                    context,
                    "create_texture",
                    {"recipe": data, "apply_to_set": self.action == "APPLY"},
                    workshop.target_id(context),
                )
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class OP_PT_workshop(PainterPanel, bpy.types.Panel):
    bl_label = "Material Workshop"
    bl_category = "Assistant"
    bl_order = 1

    def draw(self, context):
        layout = self.layout
        s = context.window_manager.open_painter_workshop
        ts = active_set(context)
        box = layout.box()
        box.label(text=bridge.label, icon="LINKED" if bridge.connection else "UNLINKED")
        if not bridge.connection:
            if ts:
                box.prop(s, "allow")
                if s.allow:
                    box.label(text=ts.name)
            box.prop(s, "setup")
            box.prop(s, "share")
            box.operator("open_painter.workshop_pair", text="Connect MCP").action = "CONNECT"
            box.operator(
                "wm.url_open", text="Connection guide", icon="HELP"
            ).url = "https://mcp.openpainter.dev/"
        else:
            session = bridge.session
            edited = next(
                (t for t in context.scene.open_painter.texture_sets if t.id == session.current),
                None,
            )
            if edited is not None:
                box.label(text=f"Editing {edited.name}", icon="TEXTURE")
            elif "SCENE" in session.grants:
                box.label(text="Can set up this scene")
            else:
                box.label(text="Local files only")
            if "VIEWS" in session.grants:
                box.label(text="Previews are shared", icon="HIDE_OFF")
            row = box.row(align=True)
            for key, text in (("TOKEN", "Copy Token"), ("CONFIG", "Copy Config")):
                row.operator("open_painter.workshop_pair", text=text).action = key
            box.operator("open_painter.workshop_pair", text="Disconnect").action = "DISCONNECT"
        if workshop.icons and "swatch" in workshop.icons:
            row = layout.row()
            row.alignment = "CENTER"
            row.template_icon(icon_value=workshop.icons["swatch"].icon_id, scale=10)
        for line in wrap(workshop.status, 34):
            layout.label(text=line)
        if workshop.latest:
            layout.operator(
                "open_painter.workshop_pair", text="Open Output", icon="FILE_FOLDER"
            ).action = "OUTPUT"
        layout.separator()
        layout.prop(s, "preset", text="")
        for key in ("years", "wear", "runoff", "height_distance"):
            layout.prop(s, key, slider=True)
        if "paint" in PRESETS[s.preset]:
            layout.prop(s, "peeling", slider=True)
        layout.prop(s, "overlay")
        if s.overlay != "none":
            box = layout.box()
            for key in (
                "color",
                "metallic",
                "roughness",
                "opacity",
                "repeats",
                "direction",
                "gate",
            ):
                box.prop(s, key)
            if s.gate != "all":
                box.prop(s, "level", slider=True)
        row = layout.row(align=True)
        row.prop(s, "seed")
        row.prop(s, "resolution", text="")
        layout.prop(s, "mesh_wear")
        if s.mesh_wear:
            layout.label(text="Bake AO and curvature first")
        row = layout.row(align=True)
        for key, text in (("PREVIEW", "Preview"), ("SAVE", "Save Maps")):
            row.operator("open_painter.workshop_generate", text=text).action = key
        if ts:
            layout.operator(
                "open_painter.workshop_generate", text="Add as Layer Folder", icon="ADD"
            ).action = "APPLY"


CLASSES = (
    OP_WorkshopSettings,
    OP_OT_workshop_generate,
    OP_OT_workshop_pair,
    bridge.OP_OT_workshop_commit,
    OP_PT_workshop,
)
