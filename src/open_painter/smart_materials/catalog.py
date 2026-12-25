"""Authored, texture-evaluated smart material recipes, ordered bottom to top.

Colors are linear RGB. Metallic colors describe conductor reflectance, not
photographs of shaded metal. Every layer is independent editable texture data;
``surface`` only supplies scalar display parameters on the output material.
Mesh-aware masks deliberately require their corresponding baked maps.
Generated scalar surface inputs add authored grain without supplying lighting,
material color, metalness or mesh-dependent wear.
"""


def surface_detail(source_id, *, scale=(1.0, 1.0), color=0.06,
                   roughness=0.04, height=None):
    """Reference shared scalar pixels with independently editable channel amounts.

    Color is multiplicative around the authored linear color; roughness is an
    additive amount. Height remains centered on 0.5, like procedural relief.
    """
    result = {"id": source_id, "scale": scale, "color": color,
              "roughness": roughness}
    if height is not None:
        result["height"] = height
    return result


def mask(kind, amount=0.35, scale=24.0, *, invert=False, contrast=None,
         procedural=None, generated_source=None, black=None, white=None,
         strength=None, operation=None, seed=None, noise_strength=None,
         uv_scale=None, projection=None, triplanar_hardness=None,
         edge_size=None, seed_step=None, baked=False, optional=False):
    """``baked`` reads the mesh map named by ``kind`` directly; ``optional``
    masks are skipped, not required, when that map has not been baked.
    ``seed_step`` takes the seed of the first mask of the layer that many places above
    (negative: below), so that both draw the same marks: a primer breaking off inside
    the paint's chips."""
    result = {"kind": kind, "amount": amount, "scale": scale}
    if invert:
        result["invert"] = True
    if baked:
        result["baked"] = True
    if optional:
        result["optional"] = True
    if contrast is not None:
        result["contrast"] = contrast
    for key, value in (("procedural", procedural), ("generated_source", generated_source),
                       ("black", black), ("white", white), ("strength", strength),
                       ("operation", operation), ("seed", seed),
                       ("noise_strength", noise_strength), ("uv_scale", uv_scale),
                       ("projection", projection), ("triplanar_hardness", triplanar_hardness),
                       ("edge_size", edge_size), ("seed_step", seed_step)):
        if value is not None:
            result[key] = value
    return result


def chipped(amount, scale, **settings):
    """A coat broken off along its edges: torn flakes of every size, with stretches left whole.

    ``scale``: flakes across one UV tile. A coat below takes the same scale, a slightly
    lower amount and ``seed_step`` to show as a ring inside the chips."""
    return mask("WORN_EDGES", amount, scale, contrast=7, noise_strength=1, **settings)


def rubbed(amount, scale, **settings):
    """Edges polished or worn thin by handling: soft, and stronger here than there."""
    return mask("WORN_EDGES", amount, scale, contrast=2, noise_strength=.9, **settings)


def scratched(scale=16, *, black=0, white=.65, **settings):
    """Hairlines in crossing bundles, most of them faint. ``scale``: cells per scene unit."""
    return mask("NOISE", scale=scale, procedural="FINE_SCRATCHES", black=black, white=white,
                projection="TRIPLANAR", triplanar_hardness=8, **settings)


def scored(scale=7):
    """The few deep scratches only: what cuts through a coat.

    Twice the size of the fine ones. A line thinner than a texel is drawn fainter, so at the fine
    scale none of them would pass the black level in a 1K texture, and a higher one cuts them up.
    """
    return scratched(scale, black=.12, white=.6)


def gathered(scale=6, *, strength=.75, **settings):
    """Multiplies a mask by broad clouds: marks gather where a thing is handled, and thin out elsewhere."""
    return mask("NOISE", scale=scale, procedural="CLOUD", black=.36, white=.64, strength=strength,
                projection="TRIPLANAR", **settings)


# Metallic of a film thin enough to see the metal through: oil, tarnish, soot, grime in a recess.
# At 0 its soft edge, and all of it below full opacity, would be neither metal nor not: base color
# still bright and metal already gone, a chalky outline around every stain. What lies thick on the
# metal (rust, patina, dried mud) is 0 and has a crisp mask. A single stain on bright steel leaves
# the metallic channel alone, since even a little diffuse light glows at its rim, and so do the
# films among the effects, which do not know what they will lie on.
FILM = .8


def recess(amount, scale, *, contrast=1.2, **settings):
    """Dirt and oxide where things meet: full in the corners, thinning out over what is only shaded."""
    return mask("CAVITY_DIRT", amount, scale, contrast=contrast, **settings)


def patches(scale, black, white, *, procedural="GRUNGE_MEDIUM", **settings):
    """Areas of every size with a grainy border, for films, stains and corrosion."""
    return mask("NOISE", scale=scale, procedural=procedural, black=black, white=white,
                projection="TRIPLANAR", **settings)


def flaked(scale, level, **settings):
    """What is left of a coat that came off in places, with sound paint between them.

    ``scale``: places per scene unit. ``level``: .60 loses about a third of the coat, .65 a sixth,
    .70 a twentieth. On scanned paint the places break into crumbs at their rims and rust bleeds
    out of them: ``crumbled`` and ``stained`` draw both on layers above, in the same places. A primer
    below takes a level .03 higher and shows as a ring."""
    return patches(scale, level - .012, level + .012, invert=True, **settings)


def crumbled(scale, level, seed_step):
    """The masks of the spots around what ``flaked`` took, thinning out into the sound coat.

    ``seed_step`` leads to the seed of the ``flaked`` mask, as in ``mask``."""
    return {"mask": patches(4 * scale, .535, .565),
            "mask_effects": (patches(scale, level - .105, level - .065, seed_step=seed_step),)}


def stained(scale, level, seed_step):
    """The masks of the rust that bleeds out of what ``flaked`` took: full at the rim, then fading."""
    return {"mask": patches(scale, level - .17, level - .01, seed_step=seed_step),
            "mask_effects": (patches(16, .22, .66),)}


def rusting_through(scale, level, seed_step):
    """Two layers above a flaked coat on steel: rust stains on the paint, then the small spots."""
    return (layer("Rust stain", (.20, .060, .018), .86, channels=("BASE_COLOR", "ROUGHNESS"), opacity=.75,
                  **stained(scale, level, seed_step)),
            layer("Rust spots", DARK_RUST, .94, projection="TRIPLANAR", height_range=(.494, .510),
                  generated_source=surface_detail("rust_relief_v2", color=.65, roughness=.075),
                  **crumbled(scale, level, seed_step - 1)))


def layer(name, color, roughness, metallic=0.0, *, procedural=None,
          scale=24.0, detail=0.12, height=None, mask=None, mask_effects=(),
          generated_source=None, channels=None, opacity=None, height_value=None,
          height_range=None, projection=None, triplanar_hardness=None,
          normal_map=None, blend_mode=None, fields=None):
    """``normal_map`` names a baked mesh map used as the Normal channel image;
    ``blend_mode`` sets the layer blend (for example RNM for normal detail).
    ``fields`` gives single channels a pattern of their own, as {channel: (pattern, scale, detail)}:
    pigment is mottled broadly while its surface grain is fine."""
    result = {"name": name, "color": color, "roughness": roughness,
              "metallic": metallic, "scale": scale, "detail": detail}
    if normal_map:
        result["normal_map"] = normal_map
    if blend_mode:
        result["blend_mode"] = blend_mode
    if procedural:
        result["procedural"] = procedural
    if height is not None:
        result["height"] = height
    if mask:
        result["mask"] = mask
    if mask_effects:
        result["mask_effects"] = list(mask_effects)
    if generated_source:
        result["generated_source"] = generated_source
    if fields:
        result["channel_procedurals"] = {
            channel: {"id": pattern, "scale": size, "detail": strength}
            for channel, (pattern, size, strength) in fields.items()}
    if channels is not None:
        result["channels"] = channels
    if opacity is not None:
        result["opacity"] = opacity
    if height_value is not None:
        result["height_value"] = height_value
    for key, value in (("height_range", height_range), ("projection", projection),
                       ("triplanar_hardness", triplanar_hardness)):
        if value is not None:
            result[key] = value
    return result


def sprayed(name, color, roughness, *, chips, primer, flake=64, peel=(.5122, .5138), scuffs=.4):
    """A sprayed coat worn as paint wears, as four layers: primer, the coat, rubbed and scuffed areas.

    The primer breaks off a little inside the paint's chips, so a ring of it shows around the bare
    metal. What lies above the coat is neutral or roughness only: a new paint colour needs no other
    change. Coats are thin: a hundredth of the height range reads as an edge, a tenth as embossing."""
    return (
        layer("Primer", primer, .74, height_value=.506,
              mask=chipped(chips, flake, invert=True, seed_step=1)),
        layer(name, color, roughness, height_range=peel, projection="TRIPLANAR",
              fields={"BASE_COLOR": ("CLOUD", 5.5, .22), "ROUGHNESS": ("CLOUD", 5.5, .28),
                      "HEIGHT": ("ORANGE_PEEL", 66, 1)},
              mask=chipped(min(chips + .07, 1), flake, invert=True)),
        layer("Rubbed paint", color, max(roughness - .13, .1), channels=("ROUGHNESS",), opacity=.6,
              mask=rubbed(min(chips + .2, 1), flake / 3)),
        layer("Scuffed paint", (.30, .29, .27), min(roughness + .15, 1), channels=("BASE_COLOR", "ROUGHNESS"),
              opacity=scuffs, mask=scratched(19), mask_effects=(gathered(),)),
    )


def recipe(category, description, *layers, surface=None, version=1, modules=()):
    """A catalog entry; ``modules`` nests catalog modules as (name, {layer: {field: value}})."""
    result = {"category": category, "description": description, "layers": list(layers), "version": version}
    if surface:
        result["surface"] = surface
    if modules:
        result["modules"] = list(modules)
    return result


# Approximate measured linear metal F0 values; alloys remain authored estimates.
STEEL = (0.68, 0.69, 0.68)
ALUMINUM = (0.916, 0.923, 0.924)
CHROME = (0.550, 0.556, 0.553)
COPPER = (1.000, 0.650, 0.527)
BRASS = (0.780, 0.570, 0.260)
BRONZE = (0.610, 0.375, 0.160)
ZINC = (0.876, 0.869, 0.854)
RUST = (0.230, 0.059, 0.018)
DARK_RUST = (0.074, 0.022, 0.012)
DIRT = (0.049, 0.032, 0.020)
DUST = (0.230, 0.184, 0.133)
OIL = (0.024, 0.020, 0.014)
PATINA = (0.055, 0.260, 0.175)


CATALOG = {
    # Metals ---------------------------------------------------------------
    "Clean Brushed Steel": recipe("Metals",
        "Fine parallel brushing with shallow hairlines that alter roughness rather than paint white marks.",
        layer("Brushed steel", STEEL, .29, 1, height=.005,
              generated_source=surface_detail("brushed_relief_v2", scale=(1.5, 1), color=.03, roughness=.09, height=.005)),
        layer("Micro scratches", STEEL, .39, 1, channels=("ROUGHNESS", "HEIGHT"), opacity=.32, height_value=.497,
              mask=scratched(), mask_effects=(gathered(),)),
        surface={"anisotropy": .65},
        version=2),
    "Worn Brushed Steel": recipe("Metals",
        "Brushed grain with isolated handling scratches, polished high points and fine cavity grime.",
        layer("Brushed substrate", STEEL, .37, 1, height=.008,
              generated_source=surface_detail("brushed_relief_v2", scale=(1.5, 1), color=.06, roughness=.11, height=.008)),
        layer("Cross scratches", STEEL, .56, 1, channels=("ROUGHNESS", "HEIGHT"), opacity=.75, height_value=.489,
              mask=scratched(12, white=.55), mask_effects=(gathered(),)),
        layer("Polished edges", STEEL, .19, 1, channels=("ROUGHNESS",), opacity=.65,
              mask=rubbed(.45, 26)),
        layer("Handling oils", STEEL, .26, 1, channels=("ROUGHNESS",), opacity=.14,
              mask=mask("NOISE", scale=6, procedural="FINGERPRINTS")),
        layer("Recess grime", DIRT, .84, FILM, opacity=.75,
              mask=recess(.31, 75, noise_strength=.65),
              mask_effects=(patches(30, .30, .56, procedural="GRUNGE_FINE"),)),
        surface={"anisotropy": .48},
        version=2),
    "Machined Aluminum": recipe("Metals",
        "Fine cutter striations and a restrained anisotropic aluminum response without embossed concentric rings.",
        layer("Aluminum stock", ALUMINUM, .29, 1, height=.007,
              generated_source=surface_detail("brushed_relief_v2", scale=(1, 1), color=.025, roughness=.10, height=.007)),
        layer("Machining pass variation", ALUMINUM, .35, 1, channels=("ROUGHNESS",), opacity=.50,
              generated_source=surface_detail("brushed_relief_v2", scale=(1, 1), color=0, roughness=.075)),
        surface={"anisotropy": .72},
        version=2),
    "Scratched Aluminum": recipe("Metals",
        "Machined aluminum with sparse tapered cuts and small localized dents.",
        layer("Aluminum substrate", ALUMINUM, .34, 1, height=.007,
              generated_source=surface_detail("brushed_relief_v2", scale=(1.5, 1.5), color=.035, roughness=.09, height=.007)),
        layer("Deep scratches", ALUMINUM, .60, 1, channels=("ROUGHNESS", "HEIGHT"), opacity=.85, height_value=.488,
              mask=scratched(9, white=.55), mask_effects=(
                  scratched(19, white=.55, operation="ADD", strength=.6), gathered(strength=.55))),
        # 0.12.2: dents used to be flat (0.498) and nearly masked out; they are now real recesses
        # whose presence (opacity) and depth read on their own.
        layer("Impact dents", ALUMINUM, .39, 1, channels=("ROUGHNESS", "HEIGHT"), opacity=.60, height_value=.484,
              mask=mask("NOISE", scale=15, procedural="RUST_PITTING", black=.12, white=.95, projection="TRIPLANAR",
                        triplanar_hardness=8), mask_effects=(patches(5, .50, .56),)),
        layer("Worn edges", ALUMINUM, .21, 1, channels=("ROUGHNESS",),
              mask=rubbed(.45, 26)),
        version=3),
    "Cast Iron": recipe("Metals",
        "Dark porous oxide skin over cast iron, with fine casting pits and restrained exposed creases.",
        layer("Iron casting", (.56, .54, .51), .62, 1, height=.018,
              generated_source=surface_detail("cast_iron_grain", scale=(1.5, 1.5), color=.10, roughness=.10, height=.018), projection="TRIPLANAR"),
        layer("Casting oxide skin", (.029, .031, .029), .78, height=.030,
              mask=rubbed(.22, 34, invert=True),
              generated_source=surface_detail("cast_iron_grain", scale=(1, 1), color=.38, roughness=.13, height=.030), projection="TRIPLANAR"),
        layer("Pinpoint oxidation", DARK_RUST, .92, opacity=.45,
              mask=mask("RUST", .15, 95, noise_strength=.65),
              mask_effects=(mask("NOISE", generated_source={"id":"rust_detail", "scale":(2, 2)}, black=.46, white=.72),)),
        layer("Cavity deposits", DIRT, .92, opacity=.65, mask=recess(.25, 70)),
        version=2),
    "Raw Industrial Steel": recipe("Metals",
        "Dark rolled steel with a thin grain-correlated mill-scale skin, shallow rolling scratches and small oxidation sites.",
        layer("Rolled steel", STEEL, .45, 1, height=.007,
              generated_source=surface_detail("brushed_relief_v2", scale=(1.5, 1), color=.065, roughness=.10, height=.007)),
        layer("Blue black mill scale", (.045, .061, .073), .60, .25,
              generated_source=surface_detail("cast_iron_grain", color=.38, roughness=.09), projection="TRIPLANAR"),
        layer("Rolling scratches", (.36, .37, .38), .40, 1, opacity=.45, height_value=.493,
              mask=scratched(10, white=.6), mask_effects=(gathered(strength=.6),), channels=("BASE_COLOR", "ROUGHNESS", "METALLIC", "HEIGHT")),
        layer("Light flash rust", RUST, .84, opacity=.40,
              mask=mask("RUST", .10, 95, noise_strength=.7),
              mask_effects=(mask("NOISE", generated_source={"id":"rust_detail", "scale":(2, 2)}, black=.50, white=.72),)),
        version=2),
    "Polished Chrome": recipe("Metals",
        "Mirror chromium with faint roughness hairlines, wipe residue and recognizable fingerprint ridges.",
        layer("Polished chromium", CHROME, .065, 1),
        layer("Hairline scratches", CHROME, .24, 1, channels=("ROUGHNESS", "HEIGHT"), opacity=.25, height_value=.497,
              mask=scratched(), mask_effects=(gathered(),)),
        # 0.12.2: the wipe haze used to be a 0.085 roughness step at 22 % opacity, invisible on the
        # mirror; it is now a readable haze that Wipe Marks can remove or strengthen.
        layer("Wipe smudges", CHROME, .30, 1, channels=("ROUGHNESS",), opacity=.35,
              mask=mask("NOISE", generated_source={"id":"surface_smudges"}, black=.44, white=.72)),
        layer("Fingerprints", CHROME, .25, 1, channels=("ROUGHNESS",), opacity=.15,
              mask=mask("NOISE", scale=15, procedural="FINGERPRINTS"), mask_effects=(gathered(strength=1),)),
        version=4),
    "Old Brass": recipe("Metals",
        "Warm brass under a broken brown tarnish, dark in the recesses and rubbed bright where hands reach it.",
        layer("Brass alloy", BRASS, .30, 1, projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_MEDIUM", 14, .22), "ROUGHNESS": ("GRUNGE_FINE", 26, .55)}),
        layer("Brown tarnish", (.19, .112, .043), .54, FILM, opacity=.90, height_value=.5015,
              mask=patches(3, .05, .75), projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_FINE", 24, .75), "ROUGHNESS": ("GRUNGE_FINE", 24, .45)}),
        layer("Handling scratches", BRASS, .46, 1, channels=("ROUGHNESS", "HEIGHT"), opacity=.50, height_value=.496,
              mask=scratched(), mask_effects=(gathered(),)),
        layer("Dark recess oxidation", (.038, .033, .016), .88, FILM, opacity=.85,
              mask=recess(.45, 60, noise_strength=.65)),
        layer("Touched edges", BRASS, .20, 1, opacity=.70, mask=rubbed(.30, 18),
              mask_effects=(gathered(8, strength=1),)),
        version=2),
    "Antique Bronze": recipe("Metals",
        "Smooth aged bronze with shallow casting grain and granular green oxidation concentrated in recesses.",
        layer("Bronze casting", BRONZE, .42, 1, height=.012,
              generated_source=surface_detail("cast_iron_grain", scale=(.55, .55), color=.10, roughness=.09, height=.012), projection="TRIPLANAR"),
        layer("Aged brown surface", (.105, .053, .018), .61, FILM, opacity=.90,
              generated_source=surface_detail("brass_tarnish", color=.22, roughness=.065), projection="TRIPLANAR"),
        layer("Green cavity patina", (.037, .17, .105), .89, height=.014,
              mask=recess(.40, 65, contrast=6, noise_strength=.5),
              mask_effects=(mask("NOISE", generated_source={"id":"rust_detail"}, black=.20, white=.36),),
              generated_source=surface_detail("rust_relief_v2", color=.35, roughness=.055, height=.014), projection="TRIPLANAR"),
        layer("Fine handling scratches", BRONZE, .41, 1, channels=("ROUGHNESS", "HEIGHT"), opacity=.40, height_value=.495,
              mask=scratched(), mask_effects=(gathered(),)),
        layer("Polished high points", BRONZE, .23, 1, opacity=.72, mask=rubbed(.24, 18),
              mask_effects=(gathered(8, strength=1),)),
        version=2),
    "Oxidized Copper": recipe("Metals",
        "Copper beneath fine brown oxidation and granular turquoise patina, with sheltered deposits and subtle rain washing.",
        layer("Copper sheet", COPPER, .32, 1, height=.007,
              generated_source=surface_detail("brushed_relief_v2", color=.04, roughness=.09, height=.007)),
        layer("Brown copper oxide", (.080, .036, .019), .73,
              generated_source=surface_detail("brass_tarnish", color=.30, roughness=.07), projection="TRIPLANAR"),
        layer("Turquoise patina", (.029, .205, .151), .85, height=.020,
              mask=patches(3.4, .22, .46, procedural="MULTI_FRACTAL"),
              mask_effects=(mask("NOISE", generated_source={"id":"rust_detail", "scale":(1.5, 1.5)}, black=.10, white=.46, projection="TRIPLANAR"),),
              generated_source=surface_detail("rust_relief_v2", scale=(.65,.65), color=.42, roughness=.10, height=.020), projection="TRIPLANAR"),
        layer("Sheltered green deposits", (.020, .095, .056), .91, opacity=.75,
              mask=recess(.34, 75, noise_strength=.6)),
        layer("Rain washed copper", (.21, .091, .043), .51, .45, opacity=.24,
              mask=mask("DRIPS", .13, 18, noise_strength=.35)),
        version=2),

    # Painted and coated metals -------------------------------------------
    "Worn Painted Metal": recipe("Painted and Coated Metals",
        "Paint over primer and dull steel: torn chips along the edges with a ring of primer, scuffs, a few deep scratches.",
        layer("Steel substrate", (.50, .49, .47), .50, 1, projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_MEDIUM", 21, .55), "ROUGHNESS": ("GRUNGE_MEDIUM", 17, .55)}),
        layer("Oxide beneath paint", DARK_RUST, .85, opacity=.70,
              mask=mask("RUST", .28, 75, noise_strength=.3), projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_FINE", 30, .8), "ROUGHNESS": ("GRUNGE_FINE", 30, .3)}),
        *sprayed("Blue paint coat", (.038, .133, .236), .43, chips=.24, primer=(.24, .22, .185)),
        layer("Scratched exposed steel", (.46, .45, .43), .48, 1, opacity=.70, height_value=.505,
              mask=scored(), mask_effects=(gathered(),)),
        layer("Recess dirt", DIRT, .89, opacity=.60, mask=recess(.30, 65, noise_strength=.65)),
        version=2),
    "Heavy Chipped Paint": recipe("Painted and Coated Metals",
        "Thick old paint lost in large flakes, down to a thin primer and pitted, corroded steel.",
        layer("Pitted steel", (.24, .22, .19), .73, .55, height=.012,
              generated_source=surface_detail("cast_iron_grain", color=.075, roughness=.085, height=.012), projection="TRIPLANAR", height_range=(.486, .497)),
        layer("Oxidized exposed metal", (.10, .025, .011), .91, height=.018,
              generated_source=surface_detail("rust_relief_v2", color=.85, roughness=.10, height=.018), projection="TRIPLANAR", height_range=(.489, .507)),
        layer("Old primer", (.17, .125, .095), .76, height_value=.510,
              mask=flaked(3.4, .625, seed_step=1)),
        layer("Flaking yellow paint", (.40, .17, .018), .49, projection="TRIPLANAR", height_range=(.5205, .5235),
              fields={"BASE_COLOR": ("CLOUD", 5, .28), "ROUGHNESS": ("GRUNGE_FINE", 22, .35), "HEIGHT": ("ORANGE_PEEL", 50, 1)},
              mask=flaked(3.4, .595)),
        *rusting_through(3.4, .595, -1),
        layer("Deep scoring", (.47, .48, .47), .65, 1, opacity=.50, height_value=.506,
              mask=scored(), channels=("ROUGHNESS", "HEIGHT")),
        layer("Trapped dust", (.095, .073, .044), .95, opacity=.50, mask=recess(.30, 75)),
        version=2),
    "Factory Powder-Coated Metal": recipe("Painted and Coated Metals",
        "An even satin powder coat with shallow orange peel, small chips on exposed corners and light handling marks.",
        layer("Steel beneath coating", (.52, .51, .50), .48, 1, projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_MEDIUM", 21, .4), "ROUGHNESS": ("GRUNGE_MEDIUM", 17, .4)}),
        layer("Powder coat", (.051, .065, .074), .59, height_range=(.511, .5145), projection="TRIPLANAR",
              fields={"BASE_COLOR": ("CLOUD", 5, .08), "ROUGHNESS": ("GRUNGE_FINE", 30, .16),
                      "HEIGHT": ("ORANGE_PEEL", 58, 1)},
              mask=chipped(.07, 80, invert=True)),
        layer("Light coating scratches", (.051, .065, .074), .74, channels=("ROUGHNESS", "HEIGHT"),
              opacity=.45, height_value=.5115, mask=scratched(19), mask_effects=(gathered(),)),
        version=2),
    "Military Painted Steel": recipe("Painted and Coated Metals",
        "Matte olive paint over red-brown primer: chips down to rusting steel, scuffed faces and dusty recesses.",
        layer("Armor steel", (.46, .44, .42), .60, 1, projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_MEDIUM", 21, .55), "ROUGHNESS": ("GRUNGE_MEDIUM", 17, .55)}),
        layer("Corrosion undercoat", DARK_RUST, .91, opacity=.85,
              mask=patches(9, .24, .46), projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_FINE", 30, .9), "ROUGHNESS": ("GRUNGE_FINE", 30, .3)}),
        *sprayed("Olive drab coating", (.066, .079, .030), .70, chips=.21, primer=(.125, .045, .024), scuffs=.35),
        layer("Abrasion scoring", (.44, .43, .41), .55, 1, opacity=.60, height_value=.505,
              mask=scored(), mask_effects=(gathered(),)),
        layer("Cavity earth", (.059, .043, .027), .96, opacity=.70,
              mask=recess(.39, 70, noise_strength=.65)),
        layer("Settled dust", (.16, .12, .075), .95, opacity=.22,
              mask=mask("DUST", .25, 75, noise_strength=.65), mask_effects=(patches(8, .25, .6),)),
        version=2),
    "Old Enamel Metal": recipe("Painted and Coated Metals",
        "Glossy cream enamel, yellowed in places, with fine crazing and chips that rust at their edges.",
        layer("Iron substrate", (.48, .46, .43), .58, 1, projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_MEDIUM", 21, .6), "ROUGHNESS": ("GRUNGE_MEDIUM", 17, .5)}),
        layer("Rust at coating failures", RUST, .88, opacity=.9,
              mask=mask("RUST", .55, 80, noise_strength=.3), projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_FINE", 30, 1.1), "ROUGHNESS": ("GRUNGE_FINE", 30, .3)}),
        layer("Crazed cream enamel", (.61, .54, .40), .24, height_range=(.5135, .5165), projection="TRIPLANAR",
              fields={"BASE_COLOR": ("CLOUD", 5, .16), "ROUGHNESS": ("GRUNGE_FINE", 22, .16),
                      "HEIGHT": ("ORANGE_PEEL", 34, 1)},
              mask=chipped(.24, 52, invert=True)),
        layer("Faded enamel islands", (.43, .34, .20), .40, opacity=.45, channels=("BASE_COLOR", "ROUGHNESS"),
              mask=patches(4.5, .42, .66)),
        layer("Fine crazing", (.17, .12, .07), .62, opacity=.40, height_value=.5130,
              mask=mask("NOISE", scale=26, procedural="CRACKS", black=.3, white=1, projection="TRIPLANAR",
                        triplanar_hardness=8), mask_effects=(gathered(4, strength=1),)),
        layer("Hairline surface marks", (.61, .54, .40), .50, channels=("ROUGHNESS", "HEIGHT"),
              opacity=.45, height_value=.5130, mask=scratched(19), mask_effects=(gathered(),)),
        surface={"coat_weight": .50, "coat_roughness": .18},
        version=2),
    "Rusting Painted Steel": recipe("Painted and Coated Metals",
        "Red paint with broken corrosion sites, dark rust below the paint and thin downward runoff.",
        layer("Steel substrate", STEEL, .59, 1, height=.010,
              generated_source=surface_detail("cast_iron_grain", color=.06, roughness=.07, height=.010), projection="TRIPLANAR"),
        layer("Deep oxide", DARK_RUST, .94, height=.026,
              generated_source=surface_detail("rust_relief_v2", color=.65, roughness=.075, height=.026), projection="TRIPLANAR"),
        layer("Red paint coat", (.24, .037, .026), .54, projection="TRIPLANAR", height_range=(.5195, .522),
              fields={"BASE_COLOR": ("CLOUD", 5, .26), "ROUGHNESS": ("GRUNGE_FINE", 22, .30), "HEIGHT": ("ORANGE_PEEL", 56, 1)},
              mask=flaked(3.2, .65), mask_effects=(chipped(.36, 60, invert=True),)),
        *rusting_through(3.2, .65, -1),
        layer("Active orange corrosion", (.31, .072, .014), .92, height=.016, opacity=.80,
              mask=mask("RUST", .32, 75, noise_strength=.75),
              mask_effects=(mask("NOISE", generated_source={"id":"rust_detail"}, black=.35, white=.59),),
              generated_source=surface_detail("rust_relief_v2", color=.48, roughness=.08, height=.016), projection="TRIPLANAR"),
        layer("Rust runoff", (.13, .027, .011), .79, opacity=.55,
              mask=mask("DRIPS", .27, 36, noise_strength=.65)),
        layer("Recess grime", DIRT, .91, opacity=.70, mask=recess(.26, 70)),
        version=2),
    "Automotive Painted Metal": recipe("Painted and Coated Metals",
        "Primer and saturated paint under clearcoat, with fine roughness-only wash marks and shallow hairlines.",
        layer("Body steel", STEEL, .38, 1,
              generated_source=surface_detail("brushed_relief_v2", color=.025, roughness=.025)),
        layer("Gray primer", (.25, .26, .24), .63),
        layer("Deep red base coat", (.31, .013, .022), .23, height=.002,
              generated_source=surface_detail("polymer_grain", scale=(1.6, 1.6), color=.018, roughness=.022, height=.002), projection="TRIPLANAR"),
        layer("Clearcoat wash swirls", (.31, .013, .022), .32, channels=("ROUGHNESS",), opacity=.18,
              mask=mask("NOISE", generated_source={"id":"surface_smudges"}, black=.44, white=.71)),
        layer("Fine clearcoat scratches", (.31, .013, .022), .39, channels=("ROUGHNESS", "HEIGHT"),
              opacity=.30, height_value=.497, mask=scratched(19), mask_effects=(gathered(),)),
        surface={"coat_weight": 1.0, "coat_roughness": .085}, version=4),
    "Burned Painted Metal": recipe("Painted and Coated Metals",
        "Raised heat blisters and ruptured craters share their relief, scorched rims and exposed dark interiors.",
        layer("Heat darkened steel", (.085, .077, .065), .66, FILM,
              generated_source=surface_detail("brushed_relief_v2", color=.06, roughness=.055)),
        layer("Blistered green paint", (.025, .038, .018), .82,
              generated_source=surface_detail("burn_relief_v2", scale=(.55,.55), color=.25, roughness=.08),
              projection="TRIPLANAR", triplanar_hardness=8, height_range=(.478,.552)),
        layer("Charred crater interiors", (.0148, .0138, .0130), .97, opacity=1,
              channels=("BASE_COLOR","ROUGHNESS","METALLIC"),
              mask=mask("NOISE", generated_source={"id":"burn_relief_v2", "scale":(.55,.55)}, black=.30, white=.53, invert=True, projection="TRIPLANAR", triplanar_hardness=8)),
        layer("Scorched blister rims", (.040,.026,.012), .91, opacity=.76,
              channels=("BASE_COLOR","ROUGHNESS","METALLIC"),
              mask=mask("NOISE", generated_source={"id":"burn_relief_v2", "scale":(.55,.55)}, black=.63, white=.84, projection="TRIPLANAR", triplanar_hardness=8)),
        layer("Exposed crater floors", (.066,.052,.039), .76, .35, opacity=.80,
              channels=("BASE_COLOR","ROUGHNESS","METALLIC"),
              mask=mask("NOISE", generated_source={"id":"burn_relief_v2", "scale":(.55,.55)}, black=.055, white=.18, invert=True, projection="TRIPLANAR", triplanar_hardness=8)),
        layer("Protected soot", (.0145, .0140, .0135), .96, opacity=.42,
              mask=recess(.48, 50, noise_strength=.65)),
        # 0.12.2: the dust-speckle breakup left the ash with no coverage (see Burnt Wood).
        layer("Fine ash", (.24, .23, .21), .97, opacity=.50,
              mask=mask("DUST", .30, 90),
              mask_effects=(mask("NOISE", scale=35, procedural="FBM", black=.3, white=.8),)),
        version=3),

    # Rust, damage and industrial -----------------------------------------
    "Heavy Rust": recipe("Rust, Damage and Industrial",
        "Layered dark oxide and fine ragged corrosion scales, with small orange growth sites and recessed deposits.",
        layer("Steel core", STEEL, .65, 1, height=.014,
              generated_source=surface_detail("cast_iron_grain", color=.07, roughness=.08, height=.014), projection="TRIPLANAR"),
        layer("Dark oxide bed", (.055, .016, .008), .95, height=.026,
              generated_source=surface_detail("rust_relief_v2", color=.6, roughness=.07, height=.026), projection="TRIPLANAR"),
        layer("Rust flakes", (.19, .045, .012), .95, height=.044,
              mask=mask("NOISE", generated_source={"id":"rust_detail"}, black=.25, white=.53),
              generated_source=surface_detail("rust_relief_v2", color=.65, roughness=.07, height=.044), projection="TRIPLANAR"),
        layer("Bright new rust", (.34, .10, .020), .92, opacity=.85, height=.022,
              mask=mask("NOISE", generated_source={"id":"rust_detail"}, black=.50, white=.72),
              mask_effects=(patches(5, .30, .58),),
              generated_source=surface_detail("rust_relief_v2", color=.4, roughness=.055, height=.022), projection="TRIPLANAR"),
        layer("Dark rust cavities", (.028, .012, .007), .98, opacity=.75, mask=recess(.38, 70)),
        version=2),
    "Surface Rust": recipe("Rust, Damage and Industrial",
        "Brown and orange flash rust blooming in patches over largely intact brushed steel, speckled at the rims.",
        layer("Intact steel", STEEL, .47, 1, height=.006,
              generated_source=surface_detail("brushed_relief_v2", color=.04, roughness=.10, height=.006)),
        # The rust blooms in patches that break up into speckles at their rims: a brown film, and
        # orange grains a little further in on the same patches. The film keeps the gloss and the
        # metallic of the steel, and the grains begin where it is dense: either would otherwise
        # draw a white halo around the rust.
        layer("Thin brown oxide", (.23, .105, .050), .50, channels=("BASE_COLOR", "ROUGHNESS"), opacity=.9,
              mask=mask("NOISE", generated_source={"id":"rust_detail", "scale":(1.5, 1.5)}, black=.10, white=.45, projection="TRIPLANAR"),
              mask_effects=(patches(3.2, .47, .55),)),
        layer("Orange flash rust", (.17, .046, .013), .88, opacity=1,
              mask=mask("NOISE", generated_source={"id":"rust_detail", "scale":(1.5, 1.5)}, black=.42, white=.47, projection="TRIPLANAR"),
              mask_effects=(patches(3.2, .54, .565, seed_step=0),)),
        version=2),
    "Wet Rust": recipe("Rust, Damage and Industrial",
        "Dark wet corrosion with shallow granular relief, rough dry flakes and glossy moisture in recesses.",
        layer("Dark wet corrosion", (.075, .019, .008), .43, height=.020,
              generated_source=surface_detail("rust_relief_v2", color=.55, roughness=.09, height=.020), projection="TRIPLANAR"),
        layer("Dry oxide scales", (.21, .048, .011), .92, height=.018,
              mask=mask("NOISE", generated_source={"id":"rust_detail"}, black=.56, white=.73),
              generated_source=surface_detail("rust_relief_v2", color=.45, roughness=.07, height=.018), projection="TRIPLANAR"),
        layer("Surface moisture", (.075, .019, .008), .13, channels=("ROUGHNESS",), opacity=.70,
              mask=mask("NOISE", generated_source={"id":"surface_smudges"}, black=.37, white=.68)),
        layer("Wet recesses", (.030, .009, .004), .09, opacity=.75,
              mask=recess(.42, 70, noise_strength=.65)),
        version=2),
    "Galvanized Steel": recipe("Rust, Damage and Industrial",
        "Fine zinc spangles expressed mainly in reflectance and roughness, with light grain-sized oxidation.",
        layer("Zinc spangle", ZINC, .39, 1, height=0.008,
              generated_source=surface_detail("zinc_spangle", color=.26, roughness=.16, height=0.008), projection="TRIPLANAR"),
        # 0.12.2: the oxidation used to sit on the top 6 % of the spangle field at 12 % opacity
        # and never showed; it now dusts the brighter half of the spangles at a restrained opacity.
        layer("Sparse zinc oxidation", (.50, .52, .50), .80, opacity=.38,
              mask=mask("NOISE", generated_source={"id":"zinc_spangle"}, black=.60, white=.90)),
        layer("Manufacturing scratches", ZINC, .46, 1, channels=("ROUGHNESS", "HEIGHT"), opacity=.30,
              height_value=.495, mask=scratched(13), mask_effects=(gathered(),)),
        version=4),
    "Welded Steel": recipe("Rust, Damage and Industrial",
        "A raised image-authored weld bead with overlapping solidification pools over brushed steel.",
        layer("Steel sheet", STEEL, .43, 1, height=.007,
              generated_source=surface_detail("brushed_relief_v2", color=.045, roughness=.10, height=.007)),
        layer("Tempered weld shoulders", (.31, .24, .16), .51, 1, opacity=.42,
              mask=mask("NOISE", generated_source={"id":"weld_bead_v2"}, black=.015, white=.13)),
        layer("Solidified weld pools", (.40, .41, .40), .48, 1,
              mask=mask("NOISE", generated_source={"id":"weld_bead_v2"}, black=.07, white=.24),
              generated_source=surface_detail("weld_bead_v2", color=.12, roughness=.10),
              height_range=(.50, .75)),
        layer("Weld recess soot", (.020, .019, .017), .94, FILM, opacity=.55, mask=recess(.25, 70)),
        version=2),
    "Heat-Treated Metal": recipe("Rust, Damage and Industrial",
        "Nested UV-positioned straw, brown, violet and blue temper bands over fine brushed steel.",
        layer("Steel substrate", STEEL, .34, 1, height=.005,
              generated_source=surface_detail("brushed_relief_v2", color=.035, roughness=.09, height=.005)),
        layer("Straw gold temper", (.55, .38, .16), .37, 1, opacity=.82,
              mask=mask("NOISE", scale=1, procedural="LINEAR_GRADIENT", black=.20, white=.30),
              mask_effects=(mask("NOISE", scale=1, procedural="LINEAR_GRADIENT", black=.76, white=.85, invert=True),)),
        layer("Brown temper transition", (.30, .16, .069), .41, 1, opacity=.80,
              mask=mask("NOISE", scale=1, procedural="LINEAR_GRADIENT", black=.30, white=.41),
              mask_effects=(mask("NOISE", scale=1, procedural="LINEAR_GRADIENT", black=.68, white=.77, invert=True),)),
        layer("Violet temper", (.24, .13, .29), .39, 1, opacity=.86,
              mask=mask("NOISE", scale=1, procedural="LINEAR_GRADIENT", black=.41, white=.50),
              mask_effects=(mask("NOISE", scale=1, procedural="LINEAR_GRADIENT", black=.61, white=.69, invert=True),)),
        layer("Blue hot zones", (.083, .16, .30), .42, 1, opacity=.90,
              mask=mask("NOISE", scale=1, procedural="LINEAR_GRADIENT", black=.49, white=.55),
              mask_effects=(mask("NOISE", scale=1, procedural="LINEAR_GRADIENT", black=.56, white=.62, invert=True),)),
        version=2),
    "Greasy Machinery": recipe("Rust, Damage and Industrial",
        "Machined steel under a broad oil film wiped thin in streaks, with glossy grease in the recesses and dust stuck in it.",
        layer("Machined steel", STEEL, .36, 1, height=.007,
              generated_source=surface_detail("brushed_relief_v2", scale=(1.5, 1.5), color=.05, roughness=.10, height=.007)),
        layer("Maintenance scratches", STEEL, .49, 1, channels=("ROUGHNESS", "HEIGHT"), opacity=.45,
              height_value=.494, mask=scratched(14), mask_effects=(gathered(),)),
        # The film is broad and soft, wiped thin in streaks. The grease itself creeps out of the recesses.
        layer("Dragged oil film", (.060, .036, .016), .24, FILM, opacity=.85,
              mask=patches(3, .10, .70, procedural="SMUDGES", invert=True, strength=.8),
              mask_effects=(patches(1.6, .30, .60, procedural="CLOUD", strength=.8),)),
        layer("Thick grease deposits", (.030, .020, .010), .15, FILM, opacity=.95,
              mask=recess(.58, 14, contrast=5, noise_strength=1), projection="TRIPLANAR",
              fields={"BASE_COLOR": ("GRUNGE_FINE", 24, .6), "ROUGHNESS": ("CLOUD", 9, .5)}, height_value=.506),
        layer("Protected cavity grease", OIL, .19, FILM, opacity=.90, height_value=.508,
              mask=recess(.55, 65, contrast=1.4, noise_strength=.45)),
        # The dust sticks to the grease: the same recesses, a little further in.
        layer("Dust stuck in grease", (.11, .075, .040), .93, FILM, opacity=.70, height_value=.512,
              mask=recess(.42, 14, contrast=4, noise_strength=1, seed_step=-2),
              mask_effects=(patches(30, .50, .58, procedural="GRUNGE_FINE"),)),
        version=4),
    "Abandoned Machinery": recipe("Rust, Damage and Industrial",
        "Sharp broken paint over granular corrosion, with localized oil leakage, protected grime and sparse surface dust.",
        layer("Machine steel", STEEL, .63, 1, height=.014,
              generated_source=surface_detail("cast_iron_grain", color=.09, roughness=.08, height=.014), projection="TRIPLANAR"),
        layer("Deep corrosion", DARK_RUST, .94, height=.032,
              generated_source=surface_detail("rust_relief_v2", color=.62, roughness=.08, height=.032), projection="TRIPLANAR"),
        layer("Peeling teal paint", (.029, .10, .083), .73, mask=flaked(3, .62),
              mask_effects=(chipped(.45, 56, invert=True),), projection="TRIPLANAR", height_range=(.5205, .5235),
              fields={"BASE_COLOR": ("CLOUD", 5, .34), "ROUGHNESS": ("GRUNGE_FINE", 22, .35), "HEIGHT": ("ORANGE_PEEL", 50, 1)}),
        *rusting_through(3, .62, -1),
        layer("Orange corrosion blooms", (.22, .048, .012), .94, height=.018,
              mask=mask("RUST", .30, 75, noise_strength=.7),
              mask_effects=(mask("NOISE", generated_source={"id":"rust_detail"}, black=.4, white=.65),),
              generated_source=surface_detail("rust_relief_v2", color=.48, roughness=.065, height=.018), projection="TRIPLANAR"),
        layer("Stale oil leakage", OIL, .25, opacity=.72, mask=mask("DRIPS", .28, 35, noise_strength=.65)),
        layer("Dense cavity grime", DIRT, .93, opacity=.90, mask=recess(.46, 70, noise_strength=.6)),
        layer("Settled dust", (.14, .10, .065), .97, opacity=.30,
              mask=mask("DUST", .30, 80, noise_strength=.65),
              mask_effects=(mask("NOISE", generated_source={"id":"concrete_pores"}, black=.32, white=.6),)),
        version=2),

    # Plastic and rubber --------------------------------------------------
    "Injection-Molded Plastic": recipe("Plastic and Rubber",
        "Fine satin plastic texture with subtle molding-flow roughness and shallow grain.",
        layer("Molded plastic", (.12, .16, .21), .43, height=.005,
              generated_source=surface_detail("polymer_grain", scale=(2, 2), color=.022, roughness=.05, height=.005), projection="TRIPLANAR"),
        layer("Mold flow variation", (.12, .16, .21), .48, channels=("ROUGHNESS",), opacity=.18,
              mask=mask("NOISE", scale=5, procedural="GRUNGE_STREAKS", black=.30, white=.75)),
        layer("Fine molding grain", (.12, .16, .21), .51, channels=("ROUGHNESS",), opacity=.20,
              mask=mask("NOISE", generated_source={"id":"polymer_grain", "scale":(2, 2)}, black=.56, white=.75)),
        version=2),
    "Worn Hard Plastic": recipe("Plastic and Rubber",
        "Hard polymer with small stress-whitened cuts, polished edges, fine handling ridges and recessed dirt.",
        layer("Plastic body", (.035, .047, .062), .59, height=.007,
              generated_source=surface_detail("polymer_grain", scale=(1.5, 1.5), color=.045, roughness=.07, height=.007), projection="TRIPLANAR"),
        layer("Stress-whitened abrasion", (.095, .105, .12), .76, opacity=.60, height_value=.491,
              mask=scratched(17, black=.06), mask_effects=(gathered(),)),
        layer("Polished plastic edges", (.035, .047, .062), .30, channels=("ROUGHNESS",), opacity=.70,
              mask=rubbed(.40, 26)),
        layer("Oily handling smears", (.035, .047, .062), .35, channels=("ROUGHNESS",), opacity=.27,
              mask=mask("NOISE", generated_source={"id":"grease_deposits_v2", "scale":(.6,.6)}, black=.035, white=.45, projection="TRIPLANAR", triplanar_hardness=8)),
        layer("Accumulated dirt", DIRT, .88, opacity=.75, mask=recess(.29, 75)),
        version=2),
    "Soft-Touch Plastic": recipe("Plastic and Rubber",
        "Fine matte rubberized finish with shallow abrasion and restrained oily handling marks.",
        layer("Rubberized coating", (.024, .026, .028), .84, height=.005,
              generated_source=surface_detail("polymer_grain", scale=(2, 2), color=.035, roughness=.045, height=.005), projection="TRIPLANAR"),
        layer("Soft abrasion", (.034, .036, .037), .67, opacity=.40, height_value=.495,
              mask=scratched(), mask_effects=(gathered(),), channels=("ROUGHNESS", "HEIGHT")),
        layer("Handling oils", (.024, .026, .028), .57, channels=("ROUGHNESS",), opacity=.18,
              mask=mask("NOISE", generated_source={"id":"grease_deposits_v2", "scale":(.65,.65)}, black=.035, white=.45, projection="TRIPLANAR", triplanar_hardness=8)),
        version=2),
    "Sun-Damaged Plastic": recipe("Plastic and Rubber",
        "Exposure-driven bleaching of a dry polymer surface with fine open fissures and chalky micrograin.",
        layer("Original blue plastic", (.033, .094, .18), .57, height=.006,
              generated_source=surface_detail("polymer_grain", scale=(1.5, 1.5), color=.05, roughness=.065, height=.006), projection="TRIPLANAR"),
        layer("Sun bleached surface", (.13, .21, .28), .80, opacity=.85,
              mask=mask("WORLD_NORMAL", .61, 80, noise_strength=.18),
              generated_source=surface_detail("polymer_grain", color=.07, roughness=.07), projection="TRIPLANAR"),
        layer("Open weathering fissures", (.027, .047, .065), .92, opacity=.77, height_value=.482,
              mask=mask("NOISE", generated_source={"id": "rubber_cracks_v2", "scale": (1.5, 1.5)}, black=.12, white=.65, projection="TRIPLANAR", triplanar_hardness=8)),
        layer("Chalky grain", (.19, .25, .28), .94, opacity=.25,
              mask=mask("NOISE", generated_source={"id":"polymer_grain", "scale":(1.5, 1.5)}, black=.64, white=.8)),
        version=2),
    "Dirty Rubber": recipe("Plastic and Rubber",
        "Dark rubber with shallow scoring, rubbed high points and fine granular earth embedded in recesses.",
        layer("Rubber compound", (.019, .021, .020), .84, height=.012,
              generated_source=surface_detail("polymer_grain", scale=(1.5, 1.5), color=.07, roughness=.065, height=.012), projection="TRIPLANAR"),
        layer("Rubber scoring", (.028, .030, .027), .91, opacity=.60, height_value=.489,
              mask=scratched(14), mask_effects=(gathered(),), channels=("ROUGHNESS", "HEIGHT")),
        layer("Rubbed edges", (.019, .021, .020), .53, channels=("ROUGHNESS",), opacity=.75,
              mask=rubbed(.40, 26)),
        layer("Dragged earth deposits", (.13,.079,.034), .97, opacity=.90,
              mask=mask("NOISE", generated_source={"id":"grease_deposits_v2", "scale":(.65,.65)}, black=.035, white=.45, projection="TRIPLANAR", triplanar_hardness=8),
              generated_source=surface_detail("concrete_pores", scale=(2,2), color=.70, roughness=.06),
              projection="TRIPLANAR", height_range=(.503,.514)),
        layer("Embedded cavity earth", (.066, .047, .028), .98, opacity=.8, height_value=.509,
              mask=recess(.42, 75, noise_strength=.7),
              mask_effects=(mask("NOISE", generated_source={"id":"concrete_pores"}, black=.25, white=.57),)),
        version=2),
    "Cracked Old Rubber": recipe("Plastic and Rubber",
        "Dry faded rubber with open branching cracks, recessed dark fissures and dusty crevices.",
        layer("Aged rubber", (.047, .050, .044), .91, height=.014,
              generated_source=surface_detail("polymer_grain", scale=(1.5, 1.5), color=.11, roughness=.06, height=.014), projection="TRIPLANAR"),
        layer("Weathered fissure shoulders", (.030,.032,.027), .95, opacity=.65, height_value=.492,
              mask=mask("NOISE", generated_source={"id":"rubber_cracks_v2", "scale":(1.1,1.1)}, black=.025, white=.23, projection="TRIPLANAR", triplanar_hardness=8)),
        layer("Bleached patches", (.080, .082, .067), .96, opacity=.30,
              mask=mask("NOISE", generated_source={"id":"polymer_grain", "scale":(1.5, 1.5)}, black=.40, white=.71)),
        layer("Open rubber cracks", (.010,.012,.009), .97, opacity=.92, height_value=.470,
              mask=mask("NOISE", generated_source={"id":"rubber_cracks_v2", "scale":(1.1,1.1)}, black=.16, white=.65, projection="TRIPLANAR", triplanar_hardness=8)),
        layer("Dust in cracks", (.052, .039, .026), .98, opacity=.55,
              mask=recess(.28, 70, noise_strength=.65)),
        version=2),


    # Wood ----------------------------------------------------------------
    "Fresh Oak": recipe("Wood",
        "Open oak vessels and gently bending growth fibers carry actual height and roughness detail.",
        layer("Oak growth grain", (.34,.19,.075), .55, height=.022,
              generated_source=surface_detail("timber_relief_v2",scale=(2,2),color=.75,roughness=.10,height=.022)),
        layer("Open vessel beds", (.14,.069,.023), .75, opacity=.36,height_value=.489,
              mask=mask("NOISE",generated_source={"id":"timber_relief_v2","scale":(2,2)},black=.19,white=.39,invert=True)),
        layer("Fine wood fibers", (.36,.22,.09), .63, opacity=.22,channels=("ROUGHNESS",),
              mask=mask("NOISE",generated_source={"id":"timber_relief_v2","scale":(2,2)},black=.50,white=.68)),
        version=2),
    "Old Worn Wood": recipe("Wood",
        "Open weathered vessels, uneven longitudinal relief, embedded grime and shallow abrasion.",
        layer("Aged wood grain", (.15,.072,.027), .70,height=.034,
              generated_source=surface_detail("timber_relief_v2",scale=(2,2),color=.80,roughness=.12,height=.034)),
        layer("Dark open pores", (.04,.020,.008), .87,opacity=.55,height_value=.482,
              mask=mask("NOISE",generated_source={"id":"timber_relief_v2","scale":(2,2)},black=.20,white=.39,invert=True)),
        layer("Scuffed fiber bundles", (.20,.104,.039), .78,opacity=.35,height_value=.492,
              mask=scratched(14), mask_effects=(gathered(),)),
        layer("Polished edges", (.2,.1,.04), .37,channels=("ROUGHNESS",),
              mask=rubbed(.45,26)),
        layer("Crevice dirt", DIRT,.94,opacity=.55,mask=recess(.30,85)),
        version=2),
    "Painted Wood": recipe("Wood",
        "Blue paint has a raised broken film over recessed oak vessels; chips share their color and height boundary.",
        layer("Timber substrate", (.245,.150,.076), .74,height=.030,
              generated_source=surface_detail("timber_relief_v2",scale=(2,2),color=.78,roughness=.10,height=.030)),
        layer("Open timber pores", (.085,.047,.022), .86,opacity=.40,height_value=.486,
              mask=mask("NOISE",generated_source={"id":"timber_relief_v2","scale":(2,2)},black=.19,white=.39,invert=True)),
        layer("Raised blue paint film", (.035,.16,.235), .49,height_range=(.516,.529),
              generated_source=surface_detail("timber_relief_v2",scale=(2,2),color=.13,roughness=.075),
              mask=chipped(.30,56,invert=True),
              mask_effects=(mask("NOISE",generated_source={"id":"timber_relief_v2","scale":(2,2)},black=.10,white=.22),
                            patches(4,.61,.66,invert=True))),
        layer("Scored paint film", (.068,.147,.19), .69,opacity=.35,height_value=.517,
              mask=scratched(16), mask_effects=(gathered(),)),
        layer("Dark crevices",DIRT,.87,opacity=.50,mask=recess(.27,95)),
        version=2),
    "Weathered Outdoor Wood": recipe("Wood",
        "Bleached open timber vessels and uneven eroded fibers give deep dry relief beneath moisture stains.",
        layer("Weathered growth grain", (.17,.16,.137), .86,height=.046,
              generated_source=surface_detail("timber_relief_v2",scale=(2,2),color=.84,roughness=.12,height=.046)),
        layer("Raised gray fibers", (.32,.31,.27), .94,opacity=.40,
              mask=mask("NOISE",generated_source={"id":"timber_relief_v2","scale":(2,2)},black=.51,white=.67)),
        layer("Split timber beds", (.065,.056,.04), .97,opacity=.68,height_value=.476,
              mask=mask("NOISE",generated_source={"id":"timber_relief_v2","scale":(2,2)},black=.14,white=.32,invert=True)),
        layer("Moisture tracks", (.115,.104,.081), .76,opacity=.32,mask=mask("DRIPS",.25,55)),
        layer("Crevice dirt",DIRT,.96,opacity=.55,mask=recess(.35,90)),
        version=2),
    "Burnt Wood": recipe("Wood",
        "Carbonized grain stands above open heat fissures, with sparse soft ash resting on exposed surfaces.",
        layer("Carbonized timber", (.0205, .0165, .0130), .92, height=.12,
              generated_source=surface_detail("charred_timber_v2",color=.24,roughness=.065,height=.12)),
        layer("Heat browned grain", (.036,.016,.006), .93,opacity=.48,
              mask=mask("NOISE",scale=5,procedural="FBM",black=.34,white=.65)),
        layer("Recessed charcoal fissures", (.0148, .0138, .0130), .98, opacity=.85, height_value=.452,
              mask=mask("NOISE",generated_source={"id":"charred_timber_v2"},black=.08,white=.23,invert=True)),
        # 0.12.2: the dust-speckle breakup left the ash with no coverage; a soft noise breakup
        # keeps patches of ash on the upward surfaces.
        layer("Ash coated char", (.25,.245,.225), .99,opacity=.32,
              mask=mask("DUST",.30,120),
              mask_effects=(mask("NOISE",scale=40,procedural="FBM",black=.35,white=.85),)),
        version=3),
    "Oiled Dark Wood": recipe("Wood",
        "Oiled timber retains open vessel relief while its smooth fiber crowns carry the polished highlights.",
        layer("Oiled timber grain", (.075,.028,.009), .25,height=.014,
              generated_source=surface_detail("timber_relief_v2",scale=(2,2),color=.90,roughness=.065,height=.014)),
        layer("Deep vessel pores", (.021,.009,.003), .47,opacity=.40,height_value=.493,
              mask=mask("NOISE",generated_source={"id":"timber_relief_v2","scale":(2,2)},black=.19,white=.38,invert=True)),
        layer("Handling smudges", (.08,.03,.01), .36,opacity=.18,channels=("ROUGHNESS",),
              mask=mask("NOISE",generated_source={"id":"surface_smudges"},black=.34,white=.69)),
        layer("Fine finish abrasion", (.08,.03,.01), .41,opacity=.30,channels=("ROUGHNESS","HEIGHT"),height_value=.496,
              mask=scratched(), mask_effects=(gathered(),)),
        surface={"coat_weight":.20,"coat_roughness":.20},
        version=2),

    # Stone, concrete and construction ------------------------------------
    "Rough Concrete": recipe("Stone, Concrete and Construction",
        "Rough cement has multiscale aggregate relief and recessed air pockets distributed without UV stretching.",
        layer("Cement binder and grit", (.26,.25,.225), .85,height=.060,projection="TRIPLANAR",
              generated_source=surface_detail("cement_relief_v2",scale=(.75,.75),color=.35,roughness=.12,height=.060)),
        layer("Exposed aggregate crowns", (.30,.28,.245), .78,opacity=.32,
              mask=mask("NOISE",generated_source={"id":"cement_relief_v2","scale":(.75,.75)},projection="TRIPLANAR",black=.60,white=.76)),
        layer("Open air pockets", (.13,.12,.10), .98,opacity=.45,height_value=.476,
              mask=mask("NOISE",generated_source={"id":"cement_relief_v2","scale":(.75,.75)},projection="TRIPLANAR",black=.14,white=.34,invert=True)),
        version=2),
    "Old Dirty Concrete": recipe("Stone, Concrete and Construction",
        "Worn granular cement and open spalls remain tactile beneath runoff, fine dirt and weathering.",
        layer("Weathered cement relief", (.16,.148,.118), .91,height=.075,projection="TRIPLANAR",
              generated_source=surface_detail("cement_relief_v2",color=.45,roughness=.13,height=.075)),
        layer("Deep concrete pores", (.105,.096,.073), .99,opacity=.58,height_value=.472,
              mask=mask("NOISE",generated_source={"id":"cement_relief_v2"},projection="TRIPLANAR",black=.14,white=.34,invert=True)),
        layer("Embedded mineral grime", (.040,.033,.021), .96,opacity=.72,
              mask=mask("NOISE",generated_source={"id":"brass_tarnish","scale":(.7,.7)},projection="TRIPLANAR",black=.42,white=.54,invert=True)),
        layer("Water stains", (.13,.12,.092), .78,opacity=.40,mask=mask("DRIPS",.30,45)),
        layer("Cavity dirt",DIRT,.98,opacity=.65,mask=recess(.38,100)),
        version=2),
    "Painted Concrete": recipe("Stone, Concrete and Construction",
        "A raised off-white paint film follows cement grain; irregular losses reveal rough lower substrate.",
        layer("Concrete substrate", (.22,.205,.178), .93,height=.060,projection="TRIPLANAR",
              generated_source=surface_detail("cement_relief_v2",color=.40,roughness=.11,height=.060)),
        layer("Pitted cement", (.13,.12,.096), .98,opacity=.40,height_value=.478,
              mask=mask("NOISE",generated_source={"id":"cement_relief_v2"},projection="TRIPLANAR",black=.15,white=.34,invert=True)),
        layer("Raised wall paint", (.62,.59,.49), .75,height_range=(.513,.545),projection="TRIPLANAR",
              generated_source=surface_detail("cement_relief_v2",color=.10,roughness=.08),
              mask=chipped(.27,50,invert=True),
              mask_effects=(flaked(3.2,.645),)),
        layer("Crumbled paint", (.22,.205,.178), .93,height_range=(.490,.515),projection="TRIPLANAR",
              generated_source=surface_detail("cement_relief_v2",color=.40,roughness=.11), **crumbled(3.2,.645,0)),
        layer("Dirt along recesses",DIRT,.93,opacity=.55,mask=recess(.28,110)),
        version=2),
    "Polished Marble": recipe("Stone, Concrete and Construction",
        "Polished calcite veins stay nearly level, while shallow abrasion breaks the clear polished reflection.",
        layer("Marble body", (.74,.73,.69), .17,height=.004,projection="TRIPLANAR",
              generated_source=surface_detail("marble_veins",color=1.0,roughness=.025,height=.004)),
        layer("Warm mineral wisps", (.25,.22,.18), .21,opacity=.40,
              mask=mask("NOISE",generated_source={"id":"marble_veins"},projection="TRIPLANAR",black=.26,white=.48,invert=True)),
        layer("Polish micro abrasion", (.7,.7,.67), .31,opacity=.22,channels=("ROUGHNESS","HEIGHT"),height_value=.498,
              mask=scratched(), mask_effects=(gathered(),)),
        surface={"coat_weight":.12,"coat_roughness":.15},
        version=2),
    "Granite": recipe("Stone, Concrete and Construction",
        "Interlocking feldspar, dark mica and quartz share a mineral field with slight differential grain relief.",
        layer("Granite mineral field", (.27,.235,.20), .40,height=.010,projection="TRIPLANAR",
              generated_source=surface_detail("granite_minerals",color=.95,roughness=.10,height=.010)),
        layer("Pale feldspar", (.50,.43,.36), .47,opacity=.60,
              mask=mask("NOISE",generated_source={"id":"granite_minerals"},projection="TRIPLANAR",black=.52,white=.66)),
        layer("Dark mica", (.028,.028,.025), .34,opacity=.85,
              mask=mask("NOISE",generated_source={"id":"granite_minerals"},projection="TRIPLANAR",black=.24,white=.42,invert=True)),
        layer("Quartz grains", (.66,.63,.57), .22,opacity=.65,
              mask=mask("NOISE",generated_source={"id":"granite_minerals"},projection="TRIPLANAR",black=.67,white=.78)),
        version=2),
    "Weathered Stone": recipe("Stone, Concrete and Construction",
        "Eroded stone has open mineral relief and pitted grains, with localized dark moisture and moss.",
        layer("Stone mineral substrate", (.22,.20,.16), .84,height=.040,projection="TRIPLANAR",
              generated_source=surface_detail("granite_minerals",scale=(.7,.7),color=.95,roughness=.09,height=.040)),
        layer("Eroded surface relief", (.22,.20,.16), .90,channels=("HEIGHT",),height=.100,projection="TRIPLANAR",
              generated_source=surface_detail("cement_relief_v2",scale=(.55,.55),color=0,roughness=0,height=.100)),
        layer("Eroded grain beds", (.12,.11,.078), .97,opacity=.42,height_value=.474,
              mask=mask("NOISE",generated_source={"id":"cement_relief_v2","scale":(.55,.55)},projection="TRIPLANAR",black=.15,white=.35,invert=True)),
        layer("Dark stone cavities", (.042,.04,.027), .98,opacity=.65,mask=recess(.4,95)),
        layer("Damp mineral staining", (.08,.085,.045), .72,opacity=.40,
              mask=mask("NOISE",generated_source={"id":"surface_smudges","scale":(.65,.65)},projection="TRIPLANAR",black=.38,white=.58,invert=True)),
        layer("Optional moss buildup", (.042,.08,.015), .95,procedural="GRUNGE_FINE",scale=145,detail=.35,height_range=(.515,.545),projection="TRIPLANAR",
              mask=recess(.27,95),
              mask_effects=(mask("NOISE",scale=90,procedural="GRUNGE_FINE",black=.43,white=.6,projection="TRIPLANAR"),)),
        version=2),

    # Fabric and leather --------------------------------------------------
    "Worn Leather": recipe("Fabric and Leather",
        "Rounded hide grain and compressed irregular creases remain visible in the broken specular response.",
        layer("Leather grain relief", (.115,.039,.014), .54,height=.026,projection="TRIPLANAR",
              generated_source=surface_detail("leather_relief_v2",scale=(1.5,1.5),color=.30,roughness=.12,height=.026)),
        layer("Leather crease beds", (.061,.019,.006), .72,opacity=.30,height_value=.490,
              mask=mask("NOISE",generated_source={"id":"leather_relief_v2","scale":(1.5,1.5)},projection="TRIPLANAR",black=.16,white=.32,invert=True)),
        layer("Soft surface scuffing", (.15,.055,.020), .71,opacity=.40,height_value=.497,
              mask=scratched(), mask_effects=(gathered(),)),
        layer("Dark recesses", (.047,.021,.01), .77,opacity=.40,mask=recess(.26,90)),
        layer("Burnished edges", (.12,.04,.015), .32,channels=("ROUGHNESS",),
              mask=rubbed(.42,24)),
        version=2),
    "Cracked Old Leather": recipe("Fabric and Leather",
        "Dry hide uses irregular generated creases and small grain lobes, with recessed fissures and rubbed crowns.",
        layer("Dry leather grain", (.078,.030,.010), .73,height=.050,projection="TRIPLANAR",
              generated_source=surface_detail("leather_relief_v2",scale=(1.1,1.1),color=.44,roughness=.14,height=.050)),
        layer("Recessed dry fissures", (.027,.011,.004), .94,opacity=.65,height_value=.476,
              mask=mask("NOISE",generated_source={"id":"leather_relief_v2","scale":(1.1,1.1)},projection="TRIPLANAR",black=.20,white=.37,invert=True)),
        layer("Faded grain crowns", (.16,.079,.032), .84,opacity=.30,
              mask=mask("NOISE",generated_source={"id":"leather_relief_v2","scale":(1.1,1.1)},projection="TRIPLANAR",black=.54,white=.72)),
        layer("Deep stains", (.032,.017,.009), .79,opacity=.50,mask=recess(.30,95)),
        layer("Abraded hide edges", (.21,.11,.046), .88,opacity=.40,
              mask=rubbed(.42,24)),
        version=2),
    "Denim Fabric": recipe("Fabric and Leather",
        "Diagonal twill yarns have rounded height profiles, indigo warp color and fine worn thread crowns.",
        layer("Indigo twill relief", (.022,.048,.085), .85,height=.030,
              generated_source=surface_detail("denim_twill_v2",scale=(3,3),color=.43,roughness=.08,height=.030)),
        layer("Pale yarn crowns", (.09,.12,.16), .94,opacity=.19,
              mask=mask("NOISE",generated_source={"id":"denim_twill_v2","scale":(3,3)},black=.63,white=.82)),
        layer("Faded weave ridges", (.08,.13,.19), .92,opacity=.46,
              mask=rubbed(.45,26),
              mask_effects=(mask("NOISE",generated_source={"id":"denim_twill_v2","scale":(3,3)},black=.39,white=.72),)),
        layer("Cotton abrasion", (.12,.17,.22), .97,opacity=.13,
              mask=mask("NOISE",scale=5,procedural="GRUNGE_MEDIUM",black=.45,white=.8,projection="TRIPLANAR")),
        layer("Embedded dirt",DIRT,.96,opacity=.35,mask=recess(.25,95)),
        version=2),
    "Canvas Fabric": recipe("Fabric and Leather",
        "Plain woven canvas has individually raised yarns, narrow recessed crossings and restrained fiber wear.",
        layer("Canvas woven relief", (.31,.24,.15), .93,height=.034,
              generated_source=surface_detail("fabric_weave",scale=(2,2),color=.42,roughness=.075,height=.034)),
        layer("Rough fiber crowns", (.39,.32,.22), .98,opacity=.23,
              mask=mask("NOISE",generated_source={"id":"fabric_weave","scale":(2,2)},black=.58,white=.77)),
        layer("Irregular stains", (.14,.105,.06), .90,opacity=.28,
              mask=patches(5,.26,.62,procedural="GRUNGE_DIRT")),
        layer("Dirt in folds",DIRT,.99,opacity=.45,mask=recess(.30,95)),
        layer("Frayed edge fibers", (.44,.36,.25), .99,opacity=.32,
              mask=rubbed(.42,28),
              mask_effects=(mask("NOISE",generated_source={"id":"fabric_weave","scale":(2,2)},black=.49,white=.67),)),
        version=2),

    # Specialized hero materials ------------------------------------------
    "Sci-Fi Panel Surface": recipe("Specialized Hero Materials",
        "Raised fine-grained panel coating exposes lower alloy at chips; service abrasion cuts into the coating.",
        layer("Panel alloy",(.50,.49,.48),.50,1,height=.008,projection="TRIPLANAR",
              generated_source=surface_detail("machined_scratches",color=.025,roughness=.09,height=.008)),
        layer("Raised panel coating", (.037,.05,.059), .48,height_range=(.5115,.514),projection="TRIPLANAR",
              fields={"BASE_COLOR":("CLOUD",5,.12),"ROUGHNESS":("GRUNGE_FINE",26,.25),"HEIGHT":("ORANGE_PEEL",62,1)},
              mask=chipped(.08,72,invert=True)),
        layer("Contrasting repair coating", (.075,.083,.084), .49,opacity=.25,
              mask=recess(.3,110)),
        layer("Service abrasion", (.049,.064,.070), .66,opacity=.45,height_value=.5095,
              mask=scratched(18), mask_effects=(gathered(),)),
        layer("Exposed panel edges",(.60,.59,.58),.38,1,height_value=.5,
              mask=chipped(.03,72,seed_step=-3)),
        layer("Panel recess grime",DIRT,.89,opacity=.6,mask=recess(.32,110)),
        version=2),
    "Post-Apocalyptic Scrap Metal": recipe("Specialized Hero Materials",
        "Lower pitted steel, raised corrosion scales and two chipped coating levels share coherent color and relief.",
        layer("Pitted scrap steel", (.055,.054,.047), .70,.6,height=.030,projection="TRIPLANAR",
              generated_source=surface_detail("cast_iron_grain",color=.18,roughness=.12,height=.030)),
        layer("Granular rust scales",DARK_RUST,.93,height_range=(.488,.524),projection="TRIPLANAR",
              generated_source=surface_detail("rust_relief_v2",color=.70,roughness=.10),
              mask=mask("NOISE",generated_source={"id":"rust_relief_v2"},projection="TRIPLANAR",black=.25,white=.61)),
        layer("Old yellow paint film", (.30,.18,.032), .69,height_range=(.5325,.5355),projection="TRIPLANAR",
              fields={"BASE_COLOR":("CLOUD",5,.38),"ROUGHNESS":("GRUNGE_FINE",22,.35),"HEIGHT":("ORANGE_PEEL",50,1)},
              mask=chipped(.42,50,invert=True),
              mask_effects=(flaked(2.8,.59),)),
        *rusting_through(2.8,.59,0),
        layer("Later blue repair film", (.022,.07,.10), .59,height_range=(.5445,.547),projection="TRIPLANAR",
              fields={"BASE_COLOR":("CLOUD",5,.30),"ROUGHNESS":("GRUNGE_FINE",22,.30),"HEIGHT":("ORANGE_PEEL",50,1)},
              mask=patches(2.2,.59,.605), mask_effects=(flaked(2.8,.63,seed_step=-2),chipped(.5,50,invert=True))),
        layer("Abraded coating edges", (.12,.105,.075), .71,.25,opacity=.50,height_value=.522,
              mask=scored(), mask_effects=(gathered(),)),
        layer("Oil leakage",OIL,.24,opacity=.5,mask=mask("DRIPS",.3,45)),
        layer("Deep cavity grime",DIRT,.95,opacity=.7,mask=recess(.43,95)),
        layer("Windblown dust",DUST,.95,opacity=.28,mask=mask("DUST",.32,95)),
        version=2),
}
