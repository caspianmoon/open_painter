"""What one paired session may touch, and what it has made. Lives only in memory."""

from .values import ToolError

GRANTS = ("SET", "SCENE", "VIEWS")
MAX_UNDO = 24


class Session:
    def __init__(self, context, grants=(), target=None):
        self.scene = context.scene.session_uid
        self.grants = set(grants)
        self.sets = {target} if target else set()  # texture sets this session may edit
        self.current = target or ""
        self.aliases = {}
        self.made = set()  # layers and masks this session created, so it may change them again
        self.changes = []
        self.bakes = 0

    def allows(self, grant):
        return not grant or (
            bool(self.grants & {"SET", "SCENE"}) if grant == "ANY" else grant in self.grants
        )

    def require_scene(self, context):
        if context.scene.session_uid != self.scene:
            raise ToolError("Blender is showing another scene. Return to the paired scene first.")
        return context.scene

    def target(self, context, *, activate=True):
        """The texture set being edited, made active so the artist sees what changes."""
        project = self.require_scene(context).open_painter
        for index, ts in enumerate(project.texture_sets):
            if ts.id == self.current and ts.id in self.sets:
                if activate and project.active_texture_set != index:
                    project.active_texture_set = index
                return ts
        raise ToolError("No texture set is being edited. Use create_texture_set first.")

    def own(self, ts):
        self.sets.add(ts.id)
        self.current = ts.id

    def resolve(self, identifier, document, what="layer"):
        """A session alias, an ID, or the only layer of the stack ``document`` with that name."""
        if identifier in self.aliases:
            return self.aliases[identifier]
        if identifier.startswith("new:"):
            raise ToolError(f"{identifier} has not been created in this session")
        if what == "layer" and not any(layer["id"] == identifier for layer in document["layers"]):
            named = [layer["id"] for layer in document["layers"] if layer["name"] == identifier]
            if len(named) == 1:
                return named[0]
            raise ToolError(
                f"{len(named)} layers are named {identifier}; use an ID from get_material"
                if named
                else f"No layer {identifier} in this texture set"
            )
        return identifier

    def remember(self, ts, summary, before, strokes=()):
        from ..authoring.document import canonical, snapshot

        self.changes.append(
            dict(
                set=ts.id,
                summary=summary,
                before=before,
                after=canonical(snapshot(ts)),
                strokes=list(strokes),
            )
        )
        del self.changes[:-MAX_UNDO]


def unit(context):
    """Metres per scene unit, for the assistant's own arithmetic."""
    return float(context.scene.unit_settings.scale_length)


def meshes(scene):
    return [obj for obj in scene.objects if obj.type == "MESH" and not obj.library]
