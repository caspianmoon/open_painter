"""Runs one paired request: permission, argument check, then the tool itself."""

import inspect
import re

from . import output_tools, scene_tools, stack_tools, workshop
from .contract import TOOLS, check
from .values import ToolError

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
NEEDED = {
    "SET": "Turn on Allow edits to this set in Blender, then connect again.",
    "SCENE": "Turn on Allow scene setup in Blender, then connect again.",
    "ANY": "Allow set edits or scene setup in Blender, then connect again.",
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


def message(error):
    """What the assistant may read of a failure: the add-on's own sentences, without paths."""
    text = re.sub(r"(?:[A-Za-z]:)?(?:[\\/][^\\/\s'\"|:]+){2,}", "(a local file)", str(error))
    return " ".join(text.split())[:600]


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
    return result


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
    return HANDLERS[name](session, context, check(args, spec["inputSchema"]))


def is_job(value):
    return inspect.isgenerator(value)
