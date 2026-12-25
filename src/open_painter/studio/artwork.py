"""Flat artwork for decals: shapes and lettering drawn to a straight-alpha linear RGBA array.

Rows run bottom to top, as Blender images store them. Coordinates are fractions of the artwork.

A decal's image remembers what it shows, so ``refit`` can draw it again when the texture set's
resolution changes: the stack reads images with bilinear filtering and no smaller copies, and
lettering drawn for one size is stair-stepped at a smaller one and soft at a larger one.
"""

import functools
import json

import numpy as np

from .values import ToolError, color, font

MAX_SIDE = 4096
KEY = "open_painter_artwork"  # on an image: what it shows
PER_TEXEL = 3  # artwork pixels along one texel, each the average over the texel around it


def _box(shape, inside, left, bottom, right, top):
    """Anti-aliased coverage of ``inside(x, y)`` (pixel units), sampled 4 x 4 within its bounds."""
    height, width = shape
    x0, x1 = max(0, int(np.floor(left))), min(width, int(np.ceil(right)))
    y0, y1 = max(0, int(np.floor(bottom))), min(height, int(np.ceil(top)))
    coverage = np.zeros(shape, np.float32)
    if x1 <= x0 or y1 <= y0:
        return coverage
    steps = (np.arange(4) + 0.5) / 4
    total = np.zeros((y1 - y0, x1 - x0), np.float32)
    columns, rows = np.arange(x0, x1), np.arange(y0, y1)
    for dy in steps:
        for dx in steps:
            total += inside((columns + dx)[None, :], (rows + dy)[:, None])
    coverage[y0:y1, x0:x1] = total / 16
    return coverage


def rectangle(shape, left, bottom, right, top):
    height, width = shape
    x = np.arange(width)
    y = np.arange(height)
    across = np.clip(np.minimum(x + 1, right * width) - np.maximum(x, left * width), 0, 1)
    up = np.clip(np.minimum(y + 1, top * height) - np.maximum(y, bottom * height), 0, 1)
    return (up[:, None] * across[None, :]).astype(np.float32)


def polygon(shape, points):
    height, width = shape
    corners = np.asarray(points, np.float64) * (width, height)

    def inside(x, y):
        result = np.zeros(np.broadcast_shapes(x.shape, y.shape), bool)
        for (ax, ay), (bx, by) in zip(corners, np.roll(corners, -1, axis=0)):
            if ay == by:
                continue
            crosses = (ay > y) != (by > y)
            result ^= crosses & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
        return result

    (left, bottom), (right, top) = corners.min(axis=0), corners.max(axis=0)
    return _box(shape, inside, left, bottom, right, top)


def ellipse(shape, cx, cy, rx, ry):
    height, width = shape
    cx, rx, cy, ry = cx * width, abs(rx) * width, cy * height, abs(ry) * height
    if not rx or not ry:
        raise ToolError("ellipse: both radii must be above zero")
    return _box(
        shape,
        lambda x, y: ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1,
        cx - rx,
        cy - ry,
        cx + rx,
        cy + ry,
    )


def lettering(shape, content, name, at, size, spacing, align):
    """Text whose capital height is ``size`` of the artwork, standing on the baseline ``at``."""
    import blf
    import imbuf

    height, width = shape
    path = font(name)
    face = blf.load(path) if path else 0
    if face < 0:
        raise ToolError(f"Blender could not read the font {name}")
    buffer = imbuf.new((width, height), buffer_type="FLOAT")
    try:
        blf.size(face, 200.0)
        capital = blf.dimensions(face, "H")[1] or 140.0
        points = 200.0 * size * height / capital
        blf.size(face, max(1.0, points))
        blf.color(face, 1.0, 1.0, 1.0, 1.0)
        gap = spacing * size * height
        # Blender kerns a whole run; spaced lettering is set one letter at a time.
        runs = [content] if not gap else list(content)
        advance = [
            blf.dimensions(face, run + "|")[0] - blf.dimensions(face, "|")[0] for run in runs
        ]
        total = sum(advance) + gap * (len(runs) - 1)
        x = at[0] * width - total * {"LEFT": 0.0, "CENTER": 0.5, "RIGHT": 1.0}[align]
        with blf.bind_imbuf(face, buffer):
            for run, step in zip(runs, advance):
                blf.position(face, x, at[1] * height, 0)
                blf.draw_buffer(face, run)
                x += step + gap
        with buffer.with_buffer() as view:
            return np.array(view, dtype=np.float32, copy=True).reshape(height, width, 4)[..., 3]
    finally:
        buffer.free()
        if path:
            blf.unload(path)


def coverage(shape, item):
    kinds = [key for key in ("rect", "polygon", "ellipse", "text") if key in item]
    if len(kinds) != 1:
        raise ToolError("art: each item needs exactly one of rect, polygon, ellipse or text")
    kind = kinds[0]
    if kind == "rect":
        return rectangle(shape, *item["rect"])
    if kind == "polygon":
        return polygon(shape, item["polygon"])
    if kind == "ellipse":
        return ellipse(shape, *item["ellipse"])
    return lettering(
        shape,
        item["text"],
        item.get("font", ""),
        item.get("at", [0.5, 0.35]),
        item.get("size", 0.3),
        item.get("spacing", 0.0),
        item.get("align", "CENTER"),
    )


def halve(values):
    height, width = values.shape[:2]
    return values.reshape(height // 2, 2, width // 2, 2, -1).mean(axis=(1, 3), dtype=np.float32)


def bleed(rgb, alpha):
    """Carry each edge's color outward so filtering never pulls in the empty background."""
    known = alpha > 1e-4
    if not known.any():
        return rgb
    rgb = np.where(known[..., None], rgb, 0)
    for _ in range(8):
        total, weight = np.zeros_like(rgb), np.zeros(alpha.shape, np.float32)
        for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
            near = np.roll(known, step, axis=axis)
            total += np.roll(rgb, step, axis=axis) * near[..., None]
            weight += near
        fresh = ~known & (weight > 0)
        rgb[fresh] = total[fresh] / weight[fresh, None]
        known = known | fresh
    rgb[~known] = rgb[alpha > 1e-4].mean(axis=0)
    return rgb


def soften(values):
    """Each pixel as the mean of itself and its eight neighbors, the border repeated."""
    values = np.pad(values, ((1, 1), (1, 1), (0, 0)), mode="edge")
    values = values[:-2] + values[1:-1] + values[2:]
    return (values[:, :-2] + values[:, 1:-1] + values[:, 2:]) / np.float32(9)


def rasterize(art, extent, pixels, soft=False):
    """(height, width, 4) straight-alpha linear color of ``art`` on a ``extent`` shaped canvas.

    ``soft`` is for artwork with ``PER_TEXEL`` pixels to a texel: every pixel then holds what a
    whole texel around it sees, so the one point a texel samples gives clean edges anywhere.
    """
    longest = max(extent)
    width, height = (max(16, int(round(pixels * side / longest))) for side in extent)
    factor = 2 if max(width, height) * 2 <= MAX_SIDE else 1
    shape = (height * factor, width * factor)
    canvas = np.zeros((*shape, 4), np.float32)
    for index, item in enumerate(art):
        try:
            amount = coverage(shape, item) * item.get("opacity", 1.0)
        except ToolError as error:
            raise ToolError(f"art[{index}]: {error}") from None
        canvas *= 1 - amount[..., None]
        if not item.get("erase"):
            canvas += (
                np.asarray(color(item.get("color", "#ffffff")), np.float32) * amount[..., None]
            )
    if factor == 2:
        canvas = halve(canvas)
    if soft:
        canvas = soften(canvas)
    alpha = np.clip(canvas[..., 3], 0, 1)
    if not alpha.any():
        raise ToolError("art: nothing is visible inside the artwork")
    rgb = canvas[..., :3] / np.maximum(alpha, 1e-6)[..., None]
    return np.dstack([np.clip(bleed(rgb, alpha), 0, 1), alpha]).astype(np.float32)


def shaded(drawn, channel, value):
    """A channel's picture of drawn artwork: its colors, its glow, or one value in its shape."""
    if channel == "BASE_COLOR":
        return drawn
    if channel == "EMISSION":
        return np.dstack([drawn[..., :3] * np.float32(value), drawn[..., 3]])
    return np.dstack([np.full((*drawn.shape[:2], 3), value, np.float32), drawn[..., 3]])


def fitting(extent, spread, resolution):
    """(pixels, soft) of artwork for the texels under a decal of a ``resolution`` px wide set.

    ``spread`` is the density of the faces under the decal, as UV area per unit of surface.
    """
    texels = resolution * max(extent) * spread**0.5 if spread else resolution / 8
    pixels = int(np.clip(PER_TEXEL * texels, 32, 2048))
    return pixels, pixels >= 2 * texels


def remember(image, art, extent, spread, soft, channel, value):
    """Keep with a decal's image what it shows, for ``refit``."""
    image[KEY] = json.dumps(
        dict(
            drawing=dict(art=art, extent=list(extent)),
            spread=float(spread),
            soft=bool(soft),
            channel=channel,
            value=value,
        )
    )


def _drawer():
    """``rasterize`` for a note of ``remember``. A decal's channels follow each other: one drawing."""

    @functools.lru_cache(maxsize=2)
    def drawn(drawing, pixels, soft):
        told = json.loads(drawing)
        return rasterize(told["art"], told["extent"], pixels, soft)

    return drawn


def _untouched(image, told, drawn):
    """Whether a picture still shows what was drawn into it.

    An undo takes the note back and leaves the pixels, which may be the other drawing.
    """
    from ..core import image_manager

    found, drawing = image_manager.pixels(image), json.dumps(told["drawing"])
    for soft in (told["soft"], not told["soft"]):
        shows = shaded(drawn(drawing, max(image.size), soft), told["channel"], told["value"])
        if found.shape == shows.shape and np.abs(found - shows).max() <= 1 / 255:
            return True
    return False


def painted_on(images):
    """Whether somebody has painted on one of these pictures since it was drawn for a decal."""
    drawn = _drawer()
    for image in images:
        note = image.get(KEY) if image else None
        try:
            if note and not _untouched(image, json.loads(note), drawn):
                return True
        except ToolError:
            pass  # its font is missing here, so there is nothing to compare it with
    return False


def _pictures(ts):
    """(image, what it shows, wanted size) of every decal image of ``ts`` that can be redrawn."""
    for layer in ts.layers:
        if layer.decal_inline:
            for prop in layer.channels:
                note = prop.image.get(KEY) if prop.image else None
                if note:
                    told = json.loads(note)
                    size = fitting(layer.decal_extent, told["spread"], int(ts.resolution))
                    yield prop.image, told, size


def refit(ts):
    """Draw the decal artwork of a set again for the resolution the set has now.

    An image that several sets show follows the largest of them. One that was painted on since,
    or whose font this computer does not have, stays as it is. Called wherever a resolution may
    have moved: when it is set, after an undo or redo, and when a file opens.
    """
    try:
        _refit(ts)
    except Exception as error:
        from ..utils.logging import logger

        logger.warning("Decal artwork keeps its size: %s", error)


def _refit(ts):
    import bpy

    from ..core import image_manager

    pictures = {image.as_pointer(): (image, told) for image, told, _ in _pictures(ts)}
    if not pictures:
        return
    wanted = {}
    for scene in bpy.data.scenes:
        project = getattr(scene, "open_painter", None)
        for other in project.texture_sets if project else ():
            for image, _, size in _pictures(other):
                key = image.as_pointer()
                wanted[key] = max(size, wanted.get(key, size))

    drawn = _drawer()
    for key, (image, told) in pictures.items():
        pixels, soft = wanted[key]
        if pixels == max(image.size) and soft == told["soft"]:
            continue
        try:
            if not _untouched(image, told, drawn):
                continue
            drawing = drawn(json.dumps(told["drawing"]), pixels, soft)
        except ToolError:
            continue
        after = shaded(drawing, told["channel"], told["value"])
        height, width = after.shape[:2]
        image.scale(width, height)
        image_manager.write(image, after)
        image[KEY] = json.dumps(dict(told, soft=bool(soft)))
