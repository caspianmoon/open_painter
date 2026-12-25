"""What one paired session may touch, and what it has made. Lives only in memory."""

from .values import ToolError

GRANTS = ("SET", "SCENE", "VIEWS")
MAX_UNDO = 24
NO_SET = "No texture set is being edited. Use create_texture_set first."


class Session:
    def __init__(self, context, grants=(), target=None):
        self.scene = context.scene.session_uid
        self.grants = set(grants)
        self.sets = {target} if target else set()  # texture sets this session may edit
        self.current = target or ""
        self.aliases = {}
        # Layers and masks this session created, so it may change them again, and its paths:
        # stroke id -> destination id and last authored content. Both start with what an earlier
        # session painted here and nobody changed since.
        self.made, self.paths = set(), {}
        # Every state this session left its painting in. Another one is the artist's work.
        self.states = {}
        for ts in context.scene.open_painter.texture_sets:
            if ts.id == target:
                self.made, self.paths = earlier(ts)
                self.mark(ts)
        self.changes = []
        self.landed = 0  # maps a bake has stored that no undo step holds yet
        self.reaches = {}  # texture set id -> bake lengths this session chose, so they stay
        self.projections = {}  # texture set id -> the cage and ray reach fitted to its sources

    def allows(self, grant):
        return not grant or (
            bool(self.grants & {"SET", "SCENE"}) if grant == "ANY" else grant in self.grants
        )

    def require_scene(self, context):
        if context.scene.session_uid != self.scene:
            raise ToolError("Blender is showing another scene. Return to the paired scene first.")
        return context.scene

    def found(self, identifier):
        """The texture set of that id in the paired scene, whichever one Blender shows, or None.

        A job looks its set up again at every step: meanwhile the artist may have removed it.
        """
        import bpy

        scene = next((s for s in bpy.data.scenes if s.session_uid == self.scene), None)
        sets = scene.open_painter.texture_sets if scene else ()
        return next((ts for ts in sets if ts.id == identifier), None)

    def target(self, context, *, activate=True):
        """The texture set being edited, made active so the artist sees what changes."""
        project = self.require_scene(context).open_painter
        for index, ts in enumerate(project.texture_sets):
            if ts.id == self.current and ts.id in self.sets:
                if activate and project.active_texture_set != index:
                    project.active_texture_set = index
                self.review(ts)
                return ts
        raise ToolError(NO_SET)

    def mark(self, ts):
        """Remember how this session's painting looks now: call it after every change to it."""
        for identifier, state in painting(ts, self.made).items():
            known = self.states.setdefault(identifier, {})
            for part, value in state.items():
                known.setdefault(part, set()).add(value)

    def review(self, ts):
        """Painting the artist has worked on since is theirs from then on."""
        for identifier, state in painting(ts, self.made).items():
            known = self.states.get(identifier, {})
            if any(value not in known.get(part, ()) for part, value in state.items()):
                self.made.discard(identifier)

    def own(self, ts):
        self.sets.add(ts.id)
        self.current = ts.id

    def living(self, stack):
        """The ids given out so far that still name something: {alias: id}.

        An id whose layer, mask, filter or path is gone, removed or undone, is free again, so an
        assistant that takes a step back can send the corrected step under the same ids.
        """
        from ..authoring.document import canonical

        text = canonical(stack) if self.aliases else ""
        return {
            alias: held
            for alias, held in self.aliases.items()
            if held in self.paths or held in text
        }

    def resolve(self, identifier, document, what="layer"):
        """A session alias, an ID, or the only layer of the stack ``document`` with that name."""
        if identifier in self.aliases:
            held = self.aliases[identifier]
            if what == "layer" and not any(layer["id"] == held for layer in document["layers"]):
                raise ToolError(
                    f"{identifier} is no layer of this texture set now. Read get_material again"
                )
            return held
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

    def remember(self, ts, summary, before, strokes=(), edited=None, aging=None):
        from ..aging.engine import export_settings
        from ..authoring.document import canonical, snapshot

        self.changes.append(
            dict(
                set=ts.id,
                summary=summary,
                before=before,
                after=canonical(snapshot(ts)),
                strokes=list(strokes),
                edited=edited,
                aging=aging,
                aging_after=export_settings(ts.aging),
                marks=stroke_state(ts),
                locks=ts.director_locks,
            )
        )
        del self.changes[:-MAX_UNDO]
        self.mark(ts)


def painting(ts, wanted):
    """What is painted on the layers and masks among ``wanted``: {id: {stroke or picture: state}}.

    A stroke or a picture that is gone was undone or removed, which makes nothing the artist's.
    """
    keys, found = {}, {}
    for layer in ts.layers:
        parts = [(layer, [(prop.channel, prop.image) for prop in layer.channels])]
        parts = parts if layer.type == "PAINT" else []
        parts += [(m, [("", m.image)]) for m in layer.masks if m.source in {"PAINT", "STROKES"}]
        for owner, pictures in parts:
            if owner.id in wanted:
                found[owner.id] = {
                    part: (image.name_full, image.get("open_painter_pixel_revision", 0))
                    for part, image in pictures
                    if image
                }
                if owner.stroke_key:
                    keys[owner.stroke_key] = found[owner.id]
    for stroke in ts.id_data.open_painter.strokes:
        if stroke.layer_key in keys:
            keys[stroke.layer_key][stroke.id] = content(stroke, PLACE)
    return found


def content(stroke, but=()):
    """Revisions change on undo, compare actual authored values instead."""
    from hashlib import sha256

    from ..authoring.document import canonical
    from ..core.layer_stack import snapshot

    values = {key: value for key, value in snapshot(stroke).items() if key not in but}
    return sha256(canonical(values).encode()).digest()


# Where a stroke stands in the file. Selecting, copying and undoing change these and not the work.
PLACE = frozenset(
    {
        "authored",
        "id",
        "name",
        "layer_key",
        "revision",
        "order",
        "selected",
        "scope",
        "scope_version",
    }
)


def sign(stroke):
    """Leave on a stroke what it looks like now, so a later session knows it for an assistant's."""
    stroke.authored = content(stroke, PLACE).hex()


def earlier(ts):
    """The paint layers and painted masks an earlier session made and the artist left as they were,
    and the paths on them, as a session keeps them.

    One stroke the artist added or changed, or a pixel painted on the layer, makes it the artist's.
    """
    strokes = {}
    for stroke in ts.id_data.open_painter.strokes:
        strokes.setdefault(stroke.layer_key, []).append(stroke)

    def untouched(key):
        return key in strokes and all(
            stroke.authored and stroke.authored == content(stroke, PLACE).hex()
            for stroke in strokes[key]
        )

    made = {}  # layer or mask id -> stroke key
    for layer in ts.layers:
        if layer.type == "PAINT" and not any(prop.image for prop in layer.channels):
            made[layer.id] = layer.stroke_key
        made |= {m.id: m.stroke_key for m in layer.masks if m.source == "STROKES"}
    made = {identifier: key for identifier, key in made.items() if untouched(key)}
    return set(made), {
        stroke.id: (identifier, content(stroke))
        for identifier, key in made.items()
        for stroke in strokes[key]
        if stroke.path_data
    }


def stroke_state(ts):
    from ..painting.strokes import permits

    keys = {layer.stroke_key for layer in ts.layers if layer.stroke_key}
    keys.update(m.stroke_key for layer in ts.layers for m in layer.masks if m.stroke_key)
    return [
        (s.id, s.order, content(s) if s.path_data else s.revision)
        for s in ts.id_data.open_painter.strokes
        if s.layer_key in keys and permits(s, ts)
    ]


def unit(context):
    """Metres per scene unit, for the assistant's own arithmetic."""
    return float(context.scene.unit_settings.scale_length)


def meshes(scene):
    return [obj for obj in scene.objects if obj.type == "MESH" and not obj.library]
