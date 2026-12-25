"""What a mask's levels and rotation do to each named pattern, measured from the pattern itself.

The patterns do not fill the range from 0 to 1 alike: grain keeps to the middle, scratches are
zero almost everywhere. A black level picked without knowing that shows all of one pattern and
nothing of the next.
"""

import numpy as np

from ..texture_engine import procedurals

SHARES = (50, 25, 10)  # percent of the pattern that lies above the level listed for it
LEGEND = (
    "In brackets after each procedural: the levels that half, a quarter and a tenth of it lie "
    "above. Put a mask's black at the level of the share you want to see and white a little "
    "higher: close together they give crisp marks, far apart a soft fade. A pattern that covers "
    "less than a tenth lists its share instead. v: its lines run along v, which is up and down "
    "on the sides of a model and front to back on its top; rotation 1.5708 lays them across."
)
_catalog = {}


def measured(kind, side=128):
    """One pattern's bracket, such as '0.50 0.57 0.64' or '2% v'."""
    steps = (np.arange(side, dtype=np.float32) + 0.5) / side
    u, v = np.meshgrid(steps, steps)
    drawn = np.broadcast_to(
        np.asarray(procedurals.evaluate(kind, u, v, seed=1, scale=8.0, texel=1 / side), np.float32),
        u.shape,
    )
    if drawn.max() - drawn.min() < 1e-3:
        return ""
    levels = np.percentile(drawn, [100 - share for share in SHARES])
    text = " ".join(f"{level:.2f}" for level in levels)
    if levels[-1] < 0.01:
        text = f"{max(1, round(100 * float((drawn > 0.05).mean())))}%"
    across, along = (float(np.abs(np.diff(drawn, axis=axis)).mean()) for axis in (1, 0))
    return text + (" v" if across > 1.4 * along else " u" if along > 1.4 * across else "")


def catalog(kinds=procedurals.CATALOG):
    """The named patterns, or those of ``kinds``: what each is, then its levels in brackets."""
    for kind in kinds:
        if kind not in _catalog:
            level, about = measured(kind), procedurals.CATALOG[kind]
            _catalog[kind] = f"{about} [{level}]" if level else about
    return {kind: _catalog[kind] for kind in kinds}


def search(words, most=12):
    """The names of the patterns that hold any of ``words``, the best match first."""
    score = {
        kind: sum(word in f"{kind} {about}".lower().replace("_", " ") for word in words)
        for kind, about in procedurals.CATALOG.items()
    }
    return sorted((kind for kind in score if score[kind]), key=lambda kind: (-score[kind], kind))[
        :most
    ]
