"""How evenly a UV layout follows the surface it textures. Pure NumPy.

A layout that follows the surface gives a face as much texture along it as across it. A box
that is a cube scaled into a board keeps the cube's layout: every face a square, so its
thin edges get hundreds of times more texture across than along, and the large faces go
short. Detail smears along such a face, and no resolution makes up for it.
"""

import numpy as np

# A face is stretched when it gets this many times more texture one way than the other.
# Straightened strips and relaxed islands stay well under it.
STRETCHED = 2.5
# A mesh is, when such faces hold this share of its surface, or this share of its texture.
# The poles of a UV sphere are stretched too, and hold less than either.
SURFACE_SHARE = 0.1
TEXTURE_SHARE = 1 / 3


def ratios(positions, uv):
    """For each triangle: (stretch, surface area, UV area).

    ``positions`` is (n, 3, 3) surface points and ``uv`` (n, 3, 2) their UV coordinates. The
    stretch is the longer over the shorter of the two lengths that one UV unit covers on the
    surface: 1 where the layout is even. A triangle without area on either side has stretch 0.
    """
    positions, uv = np.asarray(positions, np.float64), np.asarray(uv, np.float64)
    along, across = positions[:, 1] - positions[:, 0], positions[:, 2] - positions[:, 0]
    a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    doubled = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    surface = np.linalg.norm(np.cross(along, across), axis=1) / 2
    texture = np.abs(doubled) / 2
    stretch = np.zeros(len(positions))
    # Far below one texel of the largest texture, and below any face a mesh is modelled with.
    mapped = (texture > 1e-12) & (surface > 1e-18)
    if mapped.any():
        scale = 1 / doubled[mapped][:, None]
        # How the surface point moves for a step in U, and for one in V.
        du = (along[mapped] * b[mapped][:, 1:2] - across[mapped] * a[mapped][:, 1:2]) * scale
        dv = (across[mapped] * a[mapped][:, 0:1] - along[mapped] * b[mapped][:, 0:1]) * scale
        e, f, g = (du * du).sum(axis=1), (du * dv).sum(axis=1), (dv * dv).sum(axis=1)
        spread = np.sqrt((e - g) ** 2 + 4 * f * f)
        longer = (e + g + spread) / 2
        # The two multiply to e*g - f*f: taken that way, the shorter keeps its digits.
        shorter = np.maximum(e * g - f * f, 0) / np.maximum(longer, 1e-300)
        stretch[mapped] = np.sqrt(longer / np.maximum(shorter, 1e-300))
    return stretch, surface, texture


def lengths(positions, uv):
    """How far one UV unit reaches over each triangle, along the longer of its two directions.

    A texel of an ``n`` wide texture is an ``n``th of that long there. 0 for a triangle without
    area on either side.
    """
    stretch, surface, texture = ratios(positions, uv)
    # The product of the two directions is the ratio of the areas, the stretch their quotient.
    return np.sqrt(stretch * surface / np.maximum(texture, 1e-300))


def measure(positions, uv):
    """A mesh's stretch as (worst stretch among its stretched faces, their share of the
    surface, their share of the texture). Worst is 1 when nothing is stretched."""
    stretch, surface, texture = ratios(positions, uv)
    mapped = stretch > 0
    over = stretch > STRETCHED
    if not over.any():
        return 1.0, 0.0, 0.0
    return (
        float(stretch[over].max()),
        float(surface[over].sum() / max(surface[mapped].sum(), 1e-300)),
        float(texture[over].sum() / max(texture[mapped].sum(), 1e-300)),
    )


def stretched(positions, uv):
    """The worst stretch of a mesh whose layout does not follow its surface, else None."""
    worst, of_surface, of_texture = measure(positions, uv)
    if of_surface > SURFACE_SHARE or of_texture > TEXTURE_SHARE:
        return worst
    return None
