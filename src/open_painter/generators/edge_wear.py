"""Texture-space wear: grunge breaks up curvature coverage, never creates it."""

import numpy as np

# A baked edge map is the bevelled normal against the flat one, through a smootherstep. Its root
# falls off about evenly with the distance from the edge, and reaches 1 on a right-angled crest.
CREST = 1.09

# The occlusion of a right-angled inner corner, and of a place that counts as in the open.
SHELTERED, OPEN = .5, .85


def edge_wear(curvature, ao, noise, amount, contrast, noise_strength, width=1.0, micro=None):
    # Curvature maps produced by our baker use black for flat surfaces.
    # Additive noise/amount used to generate wear on those flat pixels.
    edges = np.clip(curvature, 0, 1)
    if width < 1:
        width = max(width, 1e-4)
        # The V2 map falls off linearly across the baked radius, so a narrower
        # band is the part of it closer to the edge than (1 - width).
        edges = np.clip((edges - (1 - width)) / width, 0, 1)
    if micro is not None:
        # Anchored micro convexity has its own radius; Edge Width narrows only the baked band.
        edges = np.maximum(edges, np.clip(micro, 0, 1))
    # Erode the shoulder BEFORE boosting contrast. Otherwise strong masks
    # paint a constant-width stripe with a faint grain over its entire length.
    # Vary the reach while keeping the crest at 1 and the zero set intact.
    loss = noise_strength * (1 - np.clip(noise, 0, 1))
    cut = .75 * loss
    edges = np.maximum(edges - cut, 0) / (1 - cut)
    coverage = np.clip(edges * (2 * amount) * contrast, 0, 1) * (1 - loss)
    if ao is not None:
        coverage *= np.clip(ao, 0, 1)
    return np.clip(coverage, 0, 1)


def nearness(curvature, baked=True, width=1.0, micro=None):
    """How close a texel is to its edge: 1 on the crest, 0 from where wear no longer reaches."""
    near = np.clip(curvature, 0, 1)
    if baked:
        near = np.minimum(np.sqrt(near) * np.float32(CREST), 1)
    if width < 1:
        width = max(width, 1e-4)
        near = np.clip((near - (1 - width)) / width, 0, 1)
    return near if micro is None else np.maximum(near, np.clip(micro, 0, 1))


def reachable(ao):
    """How well a hand or another object gets at a place: 0 in an inner corner, 1 in the open.

    A baked edge map is as bright in an inner corner as on a crest. Nothing rubs in there, and wear
    in a gap is what gives a generated mask away.
    """
    return _ramp(np.clip(ao, 0, 1) - SHELTERED, OPEN - SHELTERED)


def torn(contrast):
    """How far wear breaks off in flakes instead of being rubbed thin: 0 up to contrast 2.5, 1 from 4."""
    return min(max((contrast - 2.5) / 1.5, 0), 1)


def worn_edges(near, ao, rub, flakes, amount, contrast, strength, texels=None):
    """Wear as it happens: stretches of an edge survive, others are rubbed thin or break off.

    ``edge_wear`` thins one band of even width, so every edge of a model ends up outlined. Here
    ``rub`` (``procedurals.wear_breakup``) and ``flakes`` (``procedurals.wear_flakes``), both about
    uniform, say for each place whether anything happened there. ``amount`` asks for the share of
    edges. ``contrast`` goes from metal polished by handling to a coat that chips: a field it has
    no use for (see ``torn``) may be None.
    ``texels`` is how many of them ``near`` falls from 1 to 0 over, a number or one for each place:
    a flake then ends over a texel or more, so one thinner than that is a faint mark instead of a
    row of hard dots.
    """
    cover = min(1.7 * amount, 1)
    open_to = 1 if ao is None else reachable(ao)
    share, worn = torn(contrast), 0
    if share < 1:
        # A soft shine, brightest on the crest. How far it reaches is what differs.
        hit = np.clip((rub - (1 - cover)) / max(cover, 1e-4), 0, 1)
        reach = (amount * (1 - strength) + (.15 + 1.35 * amount) * hit * strength) * open_to
        fall = np.clip((near - (1 - reach)) / np.maximum(reach, .02), 0, 1)
        worn = (1 - share) * np.clip(fall * contrast * .75, 0, 1) ** 1.3 * _ramp(reach, .05)
    if share > 0:
        # Flakes break off most easily on the crest. Further in it takes a weaker spot, so large
        # ones reach in, specks lie around them, and most of the flat between two edges is whole.
        sharp = contrast if texels is None else np.minimum(contrast, .5 * np.maximum(texels, 1), dtype=np.float32)
        likely = cover * near ** (2.6 - 1.6 * min(amount, 1)) * open_to
        broken, even = flakes - (1 - likely), near - (1 - amount)
        worn = worn + share * np.clip((even + (broken - even) * strength) * (2 * sharp) + .5, 0, 1) * _ramp(likely, .05)
    # Half a border would otherwise show beyond the map.
    return worn * _ramp(near, .08)


def _ramp(value, end):
    t = np.clip(value / end, 0, 1)
    return t * t * (3 - 2 * t)
