"""Runs one paired request: permission, argument check, then the tool itself."""

import inspect
from contextlib import contextmanager

from . import output_tools, scene_tools, stack_tools, workshop
from .contract import TOOLS, check
from .values import ToolError, message  # noqa: F401 (message is read from here)

RECIPE_TOOLS = ("list_materials", "simulate_aging", "preview_texture", "create_texture")
HANDLERS = {
    **{
        name: getattr(scene_tools, name)
        for name in (
            "inspect_scene",
            "create_texture_set",
            "configure_texture_set",
            "list_parts",
            "tag_parts",
            "bake_maps",
        )
    },
    **{
        name: getattr(stack_tools, name)
        for name in (
            "get_material",
            "search_library",
            "describe_fields",
            "author_material",
            "edit_stack",
            "paint_strokes",
            "paint_paths",
            "edit_path",
            "weather_relief",
            "aging_timeline",
            "age_material",
            "run_action",
            "undo_change",
        )
    },
    **{
        name: getattr(output_tools, name)
        for name in ("render_view", "export_textures", "measure_material")
    },
}
# The words are the Assistant tab's own, so the artist finds what the assistant names. What a
# session may do is chosen before it starts.
AGAIN = "in Blender's Assistant tab and start a new session."
NEEDED = {
    # Set up this scene allows edits as well, and is the only box when the scene has no set.
    "SET": "The artist did not allow edits. Ask them to tick Edit, with the set's name, or "
    "Set up this scene " + AGAIN,
    "SCENE": "The artist did not allow scene setup. Ask them to tick Set up this scene " + AGAIN,
    "ANY": "The artist did not allow edits. Ask them to tick Edit, with the set's name, or "
    "Set up this scene " + AGAIN,
}
# These change the file, so each one is a single undo step for the artist.
EDITS = frozenset(
    {
        "create_texture_set",
        "configure_texture_set",
        "tag_parts",
        "author_material",
        "edit_stack",
        "paint_strokes",
        "paint_paths",
        "edit_path",
        "weather_relief",
        "age_material",
        "run_action",
        "undo_change",
    }
)


def status(session, context):
    from ..constants import VERSION

    allowed = {
        "SET": "edit the texture set",
        "SCENE": "set up the scene",
        "VIEWS": "see rendered previews",
    }
    result = dict(
        connected=True,
        addon_version=VERSION,
        tools=sorted(TOOLS),
        can_apply=bool(session.sets) and session.allows("SET"),
        allowed=[allowed[grant] for grant in allowed if grant in session.grants],
    )
    if session.current:
        try:
            ts = session.target(context, activate=False)
            result["texture_set"] = dict(id=ts.id, name=ts.name, layers=len(ts.layers))
        except ToolError as error:
            result["can_apply"], result["note"] = False, str(error)
    result["next"] = next_step(session, result)
    result["guide"] = "describe_fields topic 'workflow': the steps to a production-quality result"
    return result


def next_step(session, result):
    """What an assistant should do from here, so a session never starts with a guess."""
    if not session.grants & {"SET", "SCENE"}:
        return (
            "Only the swatch tools work now (list_materials, preview_texture, create_texture). To "
            "texture the model, ask the artist to tick Set up this scene " + AGAIN
        )
    if "texture_set" not in result:
        if session.allows("SCENE"):
            return "inspect_scene, then create_texture_set on the meshes to texture."
        return "Ask the artist to choose a texture set in Blender and start a new session."
    if not result["texture_set"]["layers"]:
        if not session.allows("SCENE"):
            # This session edits one set: naming parts and baking are scene setup.
            return (
                "search_library, then edit_stack add_asset for each material. A material that "
                "needs mesh maps says so: naming parts and baking need Set up this scene, which "
                "the artist ticks " + AGAIN
            )
        return (
            "list_parts and tag_parts to name the parts, bake_maps, then search_library and "
            "edit_stack add_asset for each part."
        )
    seen = "" if session.allows("VIEWS") else " Renders stay on the artist's computer: ask them."
    return "get_material to read the stack, render_view to see it." + seen


def start(session, context, name, args):
    """The tool's result, or a generator that yields progress and returns the result."""
    spec = TOOLS[name]
    if not session.allows(spec["grant"]):
        raise ToolError(NEEDED[spec["grant"]])
    if name == "connection_status":
        check(args, spec["inputSchema"])
        return status(session, context)
    if name == "job_status":  # The companion answers this while Blender works.
        return dict(status="Idle", message="No job is running.")
    if name in RECIPE_TOOLS:
        target = (session.scene, session.current) if session.current else None
        return workshop.run(context, name, args, target if session.allows("SET") else None)
    args = check(args, spec["inputSchema"])
    if name not in EDITS:
        return HANDLERS[name](session, context, args)
    with selection_kept(session, context):
        return HANDLERS[name](session, context, args)


@contextmanager
def selection_kept(session, context):
    """The layer the artist has selected stays selected through an assistant's edit.

    Building a material or running an action works on the active layer and leaves another one
    active, and a rebuilt stack keeps the index, not the layer. The artist's next stroke would
    land on a layer they never chose. Found again by ID: an edit may move every reference.
    """

    def edited():
        project = getattr(context.scene, "open_painter", None)
        sets = project.texture_sets if project else ()
        return next((ts for ts in sets if ts.id == identifier), None)

    identifier = session.current
    ts = edited()
    chosen = ts.layers[ts.active_layer].id if ts and 0 <= ts.active_layer < len(ts.layers) else None
    try:
        yield
    finally:
        ts = edited() if chosen else None
        layers = ts.layers if ts else ()
        index = next((i for i, layer in enumerate(layers) if layer.id == chosen), None)
        if index is not None and ts.active_layer != index:
            ts.active_layer = index


def is_job(value):
    return inspect.isgenerator(value)
