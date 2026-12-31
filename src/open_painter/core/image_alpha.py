"""What the alpha of a fill's image means.

A see-through part of a color image can mean two things. On a sticker or a decal the layers
below show there: the alpha is coverage (``COVERAGE``). On glasses, lashes or a leaf the
surface itself is see-through: the color counts as stored, and the alpha is the Opacity of
the surface (``OPACITY``). Read as coverage, such a texture at the bottom of a stack is mixed
with the gray base and exports in the wrong color, and opaque.

``OPACITY`` on Base Color turns on the layer's Opacity channel, which reads the same image's
alpha as its value (``VALUE``) and follows Base Color's placement. ``IGNORE`` keeps the color
as stored and leaves the alpha unused.

Picking an image sets this by itself: ``assigned``. Files from before the setting read as
``COVERAGE``, so they look as they did. The functions take live layers or the detached
documents the assistant tools edit.
"""
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np

COVERAGE, OPACITY, IGNORE, VALUE = 'COVERAGE', 'OPACITY', 'IGNORE', 'VALUE'
ITEMS = [
    (COVERAGE, 'Show Layers Below', 'The layers below show through the see-through parts of the image, as on a decal'),
    (OPACITY, 'See-Through Surface', "The surface is see-through where the image is: the color stays as stored and "
     "the alpha goes to this layer's Opacity"),
    (IGNORE, 'Ignore', 'Use the color as stored everywhere; the alpha is not used'),
    (VALUE, 'Use as Value', "The channel's value is the image's alpha instead of its color"),
]
# Where an image lies on the surface: Opacity follows Base Color in all of it.
PLACEMENT = ('projection', 'filtering', 'tiling', 'scale', 'rotation', 'offset', 'triplanar_hardness',
             'material_mapping_version', 'material_meters_per_unit', 'material_image_extent_m', 'material_frame',
             'material_origin', 'material_axis_u', 'material_axis_v', 'material_directional', 'material_member_offset')

SOLID = .98       # an alpha this high reads as solid (compression and resizing leave 0.99)
SAMPLES = 1024    # texels along one side of the layout the mesh is looked at in
ENOUGH = 64       # see-through texels on the mesh that are more than a stray edge
_exact = 0


@contextmanager
def exact():
    """Values written inside are a recorded state (a copy, a saved material, an assistant's edit or
    its undo): nothing follows from them."""
    global _exact
    _exact += 1
    try:
        yield
    finally:
        _exact -= 1


def _quiet():
    from .layer_stack import replaying
    return _exact > 0 or replaying()


def _get(item, name):
    return item[name] if isinstance(item, dict) else getattr(item, name)


def _put(item, name, value):
    current = _get(item, name)
    array = not isinstance(value, str) and hasattr(value, '__len__')
    if (tuple(current) != tuple(value)) if array else current != value:
        if isinstance(item, dict):
            item[name] = list(value) if array else value
        else:
            setattr(item, name, value)


def _channel(layer, name):
    return next((prop for prop in _get(layer, 'channels') if _get(prop, 'channel') == name), None)


# ---- reading an image ----------------------------------------------------------------------

def role(prop):
    """How a fill's samplers read the alpha. A decal's alpha is always its outline."""
    if getattr(prop, 'projection', 'UV') == 'DECAL':
        return COVERAGE
    return getattr(prop, 'image_alpha', COVERAGE)


def sampled(prop, rgba, inside):
    """Sampled straight RGBA with the alpha put to its use. ``inside()`` is the coverage of the
    image's own tile, which stays coverage: outside an unrepeated image there is no content."""
    use = role(prop)
    if use == COVERAGE:
        return rgba
    if use == VALUE:
        rgba[..., :3] = rgba[..., 3:4]
    rgba[..., 3:4] = 1 if prop.tiling == 'REPEAT' else inside()
    return rgba


# ---- deciding for the artist ---------------------------------------------------------------

def _under(layers, identifier):
    """Layers composited before ``identifier``: children after their folder, bottom up."""
    children = {}
    for layer in layers:
        children.setdefault(_get(layer, 'parent_id'), []).append(layer)
    pending = list(reversed(children.get('', [])))
    while pending:
        layer = pending.pop()
        if _get(layer, 'id') == identifier:
            return
        yield layer
        if _get(layer, 'type') == 'FOLDER':
            pending.extend(reversed(children.get(_get(layer, 'id'), [])))


def _colored(layer):
    """Whether the layer puts a color on the surface."""
    prop = _channel(layer, 'BASE_COLOR')
    if not _get(layer, 'visible') or prop is None or not _get(prop, 'enabled'):
        return False
    return _get(layer, 'type') == 'FILL' or bool(
        _get(layer, 'type') == 'PAINT' and (_get(prop, 'image') or _get(layer, 'stroke_key')))


def solid_file(image):
    """Whether the loaded file has no alpha channel at all (gray or RGB, 8 or 16 bits)."""
    return image.depth in {8, 24, 96}


def shows_through(ts, prop):
    """Whether the set's surface reads see-through parts of the image.

    Many solid textures have an empty, transparent background around their islands. Only what
    lies on the mesh counts, one texel inside its UV borders; without a mesh, the whole image.
    """
    import bpy
    from . import image_manager
    from ..constants import OWNER
    image = _get(prop, 'image')
    if not isinstance(image, bpy.types.Image) or image.get(OWNER) or image.alpha_mode == 'NONE' or solid_file(image):
        return False   # nothing picked, or one of the add-on's own maps
    try:
        alpha = image_manager.pixels(image)[..., 3:4].copy()
    except (ValueError, RuntimeError):
        return False   # a missing file: the channel reports it
    if alpha.min() >= SOLID:
        return False
    from ..evaluation.channel_eval import _sample_fill
    from ..export.padding import ownership
    try:
        covered = ownership(ts, SAMPLES).covered if len(ts.assignments) else None
    except ValueError:
        covered = None   # no UV map, or a mesh that cannot be read now
    if covered is None or not covered.any():
        return np.count_nonzero(alpha < SOLID) * 1000 > alpha.size
    inner = covered.copy()
    inner[1:] &= covered[:-1]
    inner[:-1] &= covered[1:]
    inner[:, 1:] &= covered[:, :-1]
    inner[:, :-1] &= covered[:, 1:]
    placed = SimpleNamespace(**{name: _get(prop, name) for name in PLACEMENT})
    # A cache of its own: the set's shared one holds the mesh at the set's resolution.
    seen = _sample_fill(alpha, placed, SAMPLES, 0, SAMPLES, ts, {})[..., 0]
    return np.count_nonzero((seen < SOLID) & inner) >= ENOUGH


def _see_through_surface(ts, layers, layer, base):
    """Whether the picked image is the surface's own look, not a mark on the layers below."""
    return (_get(base, 'projection') != 'DECAL' and _get(base, 'tiling') == 'REPEAT'
            and not _get(base, 'material_mapping_version')
            and not any(_colored(item) for item in _under(layers, _get(layer, 'id')))
            and shows_through(ts, base))


def _follows(base, opacity):
    return (base is not None and opacity is not None and _get(base, 'image') is not None
            and _get(base, 'image_alpha') == OPACITY and _get(opacity, 'image_alpha') == VALUE
            and _get(opacity, 'image') == _get(base, 'image'))


def _link(base, opacity):
    """Opacity reads the alpha of Base Color's image, in the same place."""
    _put(opacity, 'image_alpha', VALUE)
    for name in PLACEMENT:
        _put(opacity, name, _get(base, name))
    _put(opacity, 'image', _get(base, 'image'))
    _put(opacity, 'enabled', True)


def _unlink(opacity, image):
    """Give back an Opacity channel that read ``image`` for Base Color."""
    if opacity is not None and _get(opacity, 'image_alpha') == VALUE and _get(opacity, 'image') == image:
        _put(opacity, 'enabled', False)
        _put(opacity, 'image', None)
        _put(opacity, 'image_alpha', COVERAGE)


def _decide(ts, layers, layer, previous):
    """An image was picked, replaced or cleared on a fill's Base Color."""
    base, opacity = _channel(layer, 'BASE_COLOR'), _channel(layer, 'OPACITY')
    if opacity is None:
        return False   # a layer from before the channel existed, or one still being built
    linked = _get(base, 'image_alpha') == OPACITY
    if not _get(base, 'image') or not _see_through_surface(ts, layers, layer, base):
        if linked:
            _put(base, 'image_alpha', COVERAGE)
            _unlink(opacity, previous)
        return False
    _put(base, 'image_alpha', OPACITY)
    own = _get(opacity, 'enabled') or _get(opacity, 'image') is not None
    if not own or (_get(opacity, 'image_alpha') == VALUE and _get(opacity, 'image') == previous):
        _link(base, opacity)   # an Opacity the artist set up stays theirs
    return True


# ---- live layers ---------------------------------------------------------------------------

def _owner(prop):
    from .owners import locate
    found = locate(prop)
    return found if found is not None and found[1] is not None and found[1].type == 'FILL' else (None, None)


def assigned(prop, previous_name):
    """``image`` of a live channel was written; ``previous_name`` is the image it had."""
    if prop.channel != 'BASE_COLOR' or _quiet():
        return
    ts, layer = _owner(prop)
    if layer is not None:
        import bpy
        with exact():
            _decide(ts, ts.layers, layer, bpy.data.images.get(previous_name) if previous_name else None)


def chosen(prop):
    """``image_alpha`` of a live channel was picked in the panel."""
    if prop.channel != 'BASE_COLOR' or _quiet():
        return
    _, layer = _owner(prop)
    if layer is not None:
        opacity = _channel(layer, 'OPACITY')
        with exact():
            if opacity is None:
                return
            if prop.image_alpha == OPACITY and prop.image is not None:
                _link(prop, opacity)
            else:
                _unlink(opacity, prop.image)


def placed(prop, layer):
    """A live Base Color changed: an Opacity that reads its image moves with it."""
    if prop.channel == 'BASE_COLOR' and prop.image_alpha == OPACITY and not _quiet():
        opacity = _channel(layer, 'OPACITY')
        if _follows(prop, opacity):
            with exact():
                for name in PLACEMENT:
                    _put(opacity, name, _get(prop, name))


# ---- assistant edits -----------------------------------------------------------------------

def settle(ts, before, after):
    """The same for an assistant's edit, on its document. Returns the names of the layers whose
    image was recognised as a see-through surface."""
    earlier = {layer['id']: _channel(layer, 'BASE_COLOR') for layer in before['layers']}
    found = []
    for layer in after['layers']:
        base, opacity = _channel(layer, 'BASE_COLOR'), _channel(layer, 'OPACITY')
        if layer['type'] != 'FILL' or base is None or opacity is None:
            continue
        old = earlier.get(layer['id'])
        image, use = (old['image'], old['image_alpha']) if old is not None else (None, COVERAGE)
        if base['image_alpha'] != use:
            if base['image_alpha'] == OPACITY and base['image'] is not None:
                _link(base, opacity)
            else:
                _unlink(opacity, image)
        elif base['image'] != image:
            if _decide(ts, after['layers'], layer, image):
                found.append(layer['name'])
        elif old is not None and _follows(base, opacity) and any(base[name] != old[name] for name in PLACEMENT):
            _link(base, opacity)
    return found
