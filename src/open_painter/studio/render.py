"""Build one ordered stack for native smart materials, previews and exported maps."""

from dataclasses import dataclass

import numpy as np

from ..aging.document import build
from ..evaluation.blend_modes import blend
from ..export.relief_ao import visibility
from ..texture_engine.filters import _smooth
from ..texture_engine.tiles import fields, tile_normal
from .motifs import motif, runoff
from .recipe import Recipe, linear


@dataclass
class Fill:
    name: str
    channels: dict
    mask: np.ndarray | None = None
    opacity: float = 1
    mode: str = "NORMAL"
    gate: tuple[float, float, bool] | None = None


def stack(recipe: Recipe, n):
    construction, age = recipe.simulate()
    doc = build(age, construction, recipe.seed)
    roles = dict(zip(doc["roles"], doc["layers"]))
    mat = construction.substrate
    masks = fields(n, recipe.seed, mat, recipe.pattern, recipe.wear)
    grain, front = masks["grain"], masks["front"]
    damage = masks["edges"]
    layers = []

    def add(
        name, color=None, rough=None, metal=None, height=None, mask=None, opacity=1, mode="NORMAL"
    ):
        channels = {"BASE_COLOR": color, "ROUGHNESS": rough, "METALLIC": metal, "HEIGHT": height}
        layers.append(
            Fill(name, {k: v for k, v in channels.items() if v is not None}, mask, opacity, mode)
        )

    bare = np.array(mat.color, np.float32)
    if recipe.color and not construction.coats:
        bare = linear(recipe.color)
    rough = mat.roughness
    grain_strength = {"WOOD": 0.65, "MINERAL": 0.43, "TEXTILE": 0.48, "LEATHER": 0.5}.get(
        mat.family, 0.17
    )
    add(mat.name, bare, rough, mat.metallic, 0.5)
    if mat.family == "WOOD" and recipe.pattern == "boards":
        uv = (np.arange(n, dtype=np.float32) + 0.5) / n
        i = np.floor(uv[None, :] * 6).astype(int)
        j = np.floor(uv[:, None] * 2 + 0.5 * (i % 2)).astype(int) % 2
        cut = np.random.default_rng(recipe.seed + 340).random((2, 6), dtype=np.float32)[j, i]
        add(
            "Heartwood",
            bare * np.array([0.62, 0.43, 0.32]),
            min(1, rough + 0.08),
            mask=cut,
            opacity=0.78,
        )
    add(
        "Surface grain",
        bare * (1 - grain_strength),
        min(1, rough + 0.15),
        height=0.52 + 0.15 * grain_strength,
        mask=grain,
    )

    # Convert the simulation's area fractions to thresholds on this seed's
    # field. Preserve the same damage locations as age changes.
    quantiles = np.quantile(front, np.linspace(0, 1, 257))

    def growth(amount):
        center = np.float32(np.interp((1 - amount) * 256, np.arange(257), quantiles))
        return _smooth(center - 0.018, center + 0.018, front)

    if mat.family == "METAL":
        oxide = max(age.oxidation, age.corrosion)
        if oxide > 0:
            color = np.array(mat.patina_color, np.float32)
            corrosion = growth(oxide) * (1 - (1 - oxide) ** 3)
            damage = np.maximum(damage, corrosion)
            add("Oxide", color * 0.38, 0.79, 0, 0.47, corrosion)
            add(
                "Corrosion grain",
                color,
                0.94,
                0,
                0.56,
                corrosion * _smooth(0.20, 0.77, masks["oxide"]),
            )
            if age.corrosion > 0.01:
                add(
                    "Pitting",
                    color * 0.15,
                    0.94,
                    0,
                    0.38,
                    corrosion * _smooth(0.72, 0.88, masks["oxide"]),
                    age.corrosion,
                )
        if age.patina > 0:
            add("Patina", mat.patina_color, 0.78, 0, 0.54, growth(age.patina), age.patina)
    elif age.wood_greying or age.bleaching or age.fade:
        add(
            "Weathered fibres" if mat.family in {"WOOD", "TEXTILE"} else "Sun fading",
            (0.58, 0.55, 0.5),
            0.82,
            mask=0.6 + 0.4 * front,
            opacity=max(age.wood_greying, age.bleaching, age.fade),
        )

    if construction.coats:
        # One damage field at nested thresholds keeps primer loss inside
        # paint loss. Edge abrasion cuts through the same stack.
        loss = max(age.coating_loss, age.coating_cracking * 0.4)
        chips = np.maximum(growth(loss) * min(1, loss * 12), masks["edges"])
        damage = chips
        if construction.primer:
            primer = construction.primer
            # Delamination spreads around breached primer as in aging.document.
            breach = max(age.primer_loss, loss * age.corrosion**0.35)
            exposed = np.maximum(
                growth(breach) * min(1, breach * 12), _smooth(0.28, 0.78, masks["edges"])
            )
            add(
                primer.name, primer.color, primer.roughness, 0, 0.56, 1 - np.minimum(chips, exposed)
            )
        film = roles["paint"]
        color = np.asarray(film["color"], np.float32)
        add(film["name"], color, film["roughness"], 0, 0.62, 1 - chips)
        add(
            "Paint variation",
            color * 0.86,
            min(1, film["roughness"] + 0.12),
            height=0.635,
            mask=masks["oxide"] * (1 - chips),
        )
        if recipe.peeling and np.max(chips) > 0:
            # Keep the curled lip on the surviving side of the breach.
            step = max(1, round(n * 0.0025))
            expanded = np.maximum.reduce(
                [np.roll(chips, k, axis=a) for a in (0, 1) for k in (-step, step)]
            )
            lip = np.clip(expanded - chips, 0, 1) * (0.5 + 0.5 * masks["oxide"])
            add("Raised paint lip", color * 0.92, 0.58, 0, 0.79, lip, recipe.peeling)
    elif recipe.wear:
        add("Polished high spots", bare, rough * 0.57, mat.metallic, 0.495, masks["edges"])

    if recipe.pattern != "continuous":
        mortar = recipe.pattern in ("brick", "hex")
        add(
            "Mortar" if mortar else "Recessed joints",
            (0.32, 0.30, 0.26) if mortar else bare * 0.24,
            0.85,
            0 if mortar else mat.metallic,
            0.24,
            masks["recess"],
        )
    if age.micro_scratching:
        add(
            "Handling scratches",
            rough=0.49,
            height=0.46,
            mask=masks["scratches"],
            opacity=age.micro_scratching,
        )
    if age.soil or age.water_staining:
        add(
            "Accumulated grime",
            (0.075, 0.05, 0.029),
            0.87,
            0,
            mask=np.maximum(masks["cavities"], masks["stains"] * front),
            opacity=max(age.soil, age.water_staining),
        )
    if age.salt:
        add(
            "Salt crystals",
            (0.69, 0.67, 0.64),
            0.92,
            0,
            0.63,
            _smooth(0.70, 0.90, 0.72 * masks["chips"] * masks["oxide"] + 0.28 * front),
            age.salt,
        )
    if age.biological:
        add(
            "Biological growth",
            (0.055, 0.096, 0.024),
            0.88,
            0,
            0.59,
            _smooth(0.48, 0.76, 0.65 * masks["stains"] + 0.35 * grain),
            age.biological,
        )
    if recipe.runoff:
        deposits = runoff(np.maximum(damage, masks["recess"]), masks, recipe.seed)
        tint = (
            (0.029, 0.11, 0.087)
            if mat.id in ("COPPER", "BRONZE", "BRASS")
            else (0.15, 0.049, 0.014)
        )
        add("Rain wash", tint, 0.78, 0, mask=deposits, opacity=recipe.runoff)
        add(
            "Mineral residue",
            (0.62, 0.48, 0.33),
            0.96,
            0,
            0.56,
            mask=_smooth(0.5, 0.95, deposits),
            opacity=0.38 * recipe.runoff,
        )
    for layer in recipe.layers:
        mask = masks.get(layer.mask)
        if mask is None and layer.mask != "full":
            mask = motif(layer.mask, n, recipe.seed, layer.repeats, layer.direction, masks)
        if layer.invert:
            mask = 1 - mask if mask is not None else np.zeros_like(grain)
        if mask is not None and layer.threshold:
            mask = np.clip((mask - layer.threshold) / (1 - layer.threshold), 0, 1)
        add(
            layer.name,
            None if layer.color is None else linear(layer.color),
            layer.roughness,
            layer.metallic,
            layer.height,
            mask,
            layer.opacity,
            layer.blend,
        )
        if layer.height_gate != "all":
            layers[-1].gate = (
                max(0, layer.level - layer.feather),
                min(1, layer.level + layer.feather),
                layer.height_gate == "below",
            )
    return layers


def render(recipe: Recipe, n):
    layers = stack(recipe, n)
    maps = {}
    # Use the same linear levels as the native composite anchor mask. Keep
    # the artist's painted mask separate so the anchor remains live on import.
    for layer in layers:
        alpha = layer.opacity
        if layer.mask is not None:
            alpha = layer.mask * alpha
        if layer.gate:
            low, high, invert = layer.gate
            gate = np.clip((maps["HEIGHT"] - low) / (high - low), 0, 1)
            alpha = alpha * (1 - gate if invert else gate)
        for channel, value in layer.channels.items():
            color = channel == "BASE_COLOR"
            if channel not in maps:
                maps[channel] = np.empty((n, n, 3) if color else (n, n), np.float32)
                maps[channel][:] = value
            else:
                weight = alpha[..., None] if color and np.ndim(alpha) else alpha
                maps[channel] = blend(
                    maps[channel], np.asarray(value, np.float32), weight, layer.mode
                )
    height = maps["HEIGHT"]
    maps["NORMAL"] = tile_normal(height, recipe.height_distance)
    if recipe.occlusion:
        ao = visibility(height, recipe.height_distance, max(2, n // 128), repeat=True)
        maps["AO"] = 1 - recipe.occlusion * (1 - ao)
    else:
        maps["AO"] = np.ones_like(height)
    return layers, maps


def preview(maps):
    """A lit material swatch. Keep all lighting out of the albedo."""
    normal = maps["NORMAL"] * 2 - 1
    x, y, z = np.moveaxis(normal, -1, 0)
    lambert = np.clip(0.74 * z - 0.46 * x + 0.49 * y, 0, 1)
    metal = maps["METALLIC"]
    rough = maps["ROUGHNESS"]
    sky = np.clip(0.5 + y * z + x * 0.35, 0, 1)
    highlight = np.exp(-(((sky - 0.63) / (0.04 + 0.24 * rough)) ** 2)) * (1 - rough) ** 2
    light = (1 - metal) * (0.19 + 0.95 * lambert) + metal * (0.17 + 0.82 * sky + highlight)
    return (
        maps["BASE_COLOR"] * light[..., None] + (0.25 * (1 - metal) * highlight)[..., None]
    ) * maps["AO"][..., None]
