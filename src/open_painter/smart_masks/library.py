"""Original, editable mesh-map mask presets; no Adobe asset dependencies."""
from ..core.layer_stack import active
from ..utils.ids import new_id

# name, generator or pattern, amount, contrast, noise strength, noise scale, seed
PRESETS = (
    # The one even line: a clean chamfer. Every other edge mask leaves stretches of an edge alone.
    ('Edge Clean', 'EDGE_WEAR', .48, 3.0, .05, 32, 1),
    ('Edge Broken', 'WORN_EDGES', .40, 6.0, 1, 65, 17),
    ('Edge Broad', 'WORN_EDGES', .60, 2.5, .70, 18, 7),
    ('Cavity Dirt', 'DIRT', .45, 3.0, .12, 24, 3),
    ('Dirt Heavy', 'DIRT', .65, 2.5, .45, 42, 11),
    ('Dirt Fine', 'DIRT', .48, 4.5, .50, 120, 23),
    ('Sharp Edge Wear', 'WORN_EDGES', .28, 9, 1, 95, 4),
    ('Soft Edge Wear', 'WORN_EDGES', .45, 1.5, .8, 40, 5),
    ('Heavy Edge Damage', 'WORN_EDGES', .75, 7, 1, 28, 6),
    ('Polished Edges', 'WORN_EDGES', .50, 1.5, .6, 110, 7),
    ('Edge Rust', 'WORN_EDGES', .55, 3.5, 1, 48, 8),
    ('Edge Paint Chips', 'WORN_EDGES', .33, 12, 1, 45, 9),
    ('Deep Cavity Dirt', 'CAVITY_DIRT', .8, 4, .3, 28, 10),
    ('Cavity Moisture', 'CAVITY_DIRT', .4, 2, .15, 18, 11),
    ('Top Surface Dust', 'DUST', .6, 1.4, .35, 48, 12),
    ('Rust Growth', 'RUST', .55, 3, .3, 36, 13),
    ('Random Scratches', 'FINE_SCRATCHES', .5, 2, 0, 21, 14),
    ('Dripping Dirt', 'DRIPS', .5, 2, .3, 28, 15),
)


def begin_wear(mask):
    """Start a new generator mask on uneven wear: the property defaults would draw an even outline."""
    mask.generator, mask.amount, mask.contrast = 'WORN_EDGES', .35, 6
    mask.noise_strength, mask.noise_scale = 1, 60


def required_maps(name):
    """The mesh maps a preset reads; a pattern reads none."""
    from ..generators import base
    kind = next((preset[1] for preset in PRESETS if preset[0] == name), None)
    return base.required_maps(kind) if kind in base.REQUIRED_MAPS else set()


def apply(ts, name, replace=False):
    _, kind, amount, contrast, noise_strength, cells, seed = next(p for p in PRESETS if p[0] == name)
    layer = active(ts)
    if layer is None:
        raise ValueError('Select a layer or folder for the smart mask.')
    from ..generators.base import REQUIRED_MAPS
    available = {m.kind for m in ts.baked_maps if m.image}
    missing = sorted(required_maps(name) - available)
    if missing:
        raise ValueError('Bake Mesh Maps first: ' + ', '.join(missing) + ' required for ' + name + '.')
    if replace:
        layer.masks.clear()
    mask = layer.masks.add()
    mask.id, mask.name = new_id(), name
    mask.operation = 'NORMAL'
    mask.amount, mask.contrast, mask.noise_strength, mask.seed = amount, contrast, noise_strength, seed
    mask.noise_scale = cells
    if kind in REQUIRED_MAPS:
        mask.source, mask.generator = 'GENERATOR', kind
    else:
        from ..evaluation.physical import density
        mask.source, mask.procedural, mask.black, mask.white = 'PROCEDURAL', kind, .02, .5
        tile = density(ts)
        if tile:
            # Across the model instead of its UV tile, at the size the tile would have given it.
            mask.projection, mask.triplanar_hardness, mask.noise_scale = 'TRIPLANAR', 8, cells / tile
    layer.active_mask = len(layer.masks) - 1
    return mask
