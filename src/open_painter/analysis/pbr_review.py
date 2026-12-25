"""What a physically based review finds in measured channels, and where on the stack it lies.

Pure NumPy, apart from the Blender-side measuring in ``material_check``: the limits an art lead
checks a material against, the sentences that report them, and the layers each one lies under.
"""

import numpy as np


# Physically based ranges an art lead checks a material against, as linear luminance. The three
# color limits are those of Adobe's PBR guide: non-metal base color from sRGB 30 (its tolerant
# floor; the strict one is 50) to 240, and raw metal from 180. Unity's validator and Filament's
# tables agree within a few steps. The roughness spread is a rule of thumb, not a standard.
def linear(level):
    """The linear value of an sRGB level from 0 to 255."""
    value = level / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


# Half a step outside each limit, so a color authored exactly on one is inside: #1e1e1e, the
# black the playbook names for paint and rubber, is no finding and #1d1d1d is.
DARKEST_DIELECTRIC = linear(29.5)
BRIGHTEST_DIELECTRIC = linear(240.5)
DARKEST_METAL = linear(179.5)
FLAT_ROUGHNESS = 0.08  # 5th to 95th percentile spread below this reads as one flat gloss
SHARE = 0.02  # a finding is reported from this share of the measured surface
# Metallic in this band is neither metal nor not. A thin film of grime, dust or tarnish over
# metal sits above it and is what dirty metal looks like (Unreal's material guide: corroded,
# dusty or rusty metal needs values between 0 and 1), so only the middle is a finding.
MIDDLE_METALLIC = (0.3, 0.7)
MIDDLE_SHARE = 0.25  # of the measured surface, before the middle band is a finding
BARE_METAL = 0.95  # above this no film lies on the metal: its color is the metal's own
HOLDER = 0.15  # a layer is named from this share of a finding's texels
COVERED = 0.5  # a mask covers a texel from this value
LUMINANCE = np.array([0.2126, 0.7152, 0.0722], np.float32)


def srgb(linear):
    value = max(0.0, min(1.0, float(linear)))
    return round(
        255 * (12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055)
    )


def findings(found):
    """Each finding of a physically based check as ``(sentence, texels)``.

    ``found`` maps a channel to its sampled values, one row a texel, the same texels in every
    channel. ``texels`` marks the ones the finding lies on, or is ``None`` for a finding of
    the surface as a whole. Each sentence names the share of the measured surface it covers,
    so a deliberate accent can be told from a material that is wrong.
    """
    result = []
    metal = found["METALLIC"][:, 0] if "METALLIC" in found else None
    if "BASE_COLOR" in found:
        color = found["BASE_COLOR"] @ LUMINANCE
        plain = np.ones(len(color), bool) if metal is None else metal < 0.5
        which = "the surface" if metal is None else "the non-metal surface"
        if plain.any():
            dark = plain & (color < DARKEST_DIELECTRIC)
            share = dark.sum() / plain.sum()
            if share >= SHARE:
                result.append(
                    (
                        f"Base color is darker than sRGB 30 (#1e1e1e) on {share:.0%} of {which}. "
                        "Nothing real is that black: charcoal is about sRGB 40 to 50, and black "
                        "paint, rubber and leather sit near sRGB 30 to 50.",
                        dark,
                    )
                )
            bright = plain & (color > BRIGHTEST_DIELECTRIC)
            share = bright.sum() / plain.sum()
            if share >= SHARE:
                result.append(
                    (
                        f"Base color is brighter than sRGB 240 on {share:.0%} of {which}. "
                        "Fresh snow is about sRGB 232; white paint and paper sit below sRGB 240.",
                        bright,
                    )
                )
        bare = None if metal is None else metal > BARE_METAL
        if bare is not None and bare.sum() >= SHARE * len(color):
            dim = bare & (color < DARKEST_METAL)
            share = dim.sum() / bare.sum()
            if share >= 0.5:
                result.append(
                    (
                        f"Base color is darker than sRGB 180 on {share:.0%} of the bare metal "
                        f"(median sRGB {srgb(np.median(color[bare]))}). Clean metal reflects sRGB "
                        "180 to 255; darken it with a dirt or oxide layer whose metallic is 0 instead, "
                        "or 0.8 for a film the metal shows through. "
                        "Gun bluing and black oxide are such a layer over bright steel.",
                        dim,
                    )
                )
    if metal is not None:
        low, high = MIDDLE_METALLIC
        middle = (metal >= low) & (metal <= high)
        share = float(np.mean(middle))
        if share >= MIDDLE_SHARE:
            result.append(
                (
                    f"Metallic is between {low} and {high} on {share:.0%} of the surface: neither "
                    "metal nor not. A film of dirt, dust or oxide over metal may sit there in "
                    "patches. Across a whole part, give the film a metallic of 0.8 or thin it until "
                    "the metal reads as metal, and set a material that was given a middle value to 0 or 1.",
                    middle,
                )
            )
    if "ROUGHNESS" in found:
        low, high = np.percentile(found["ROUGHNESS"][:, 0], [5, 95])
        if high - low < FLAT_ROUGHNESS:
            result.append(
                (
                    f"Roughness spans only {low:.2f} to {high:.2f} here: one flat gloss. Real "
                    "surfaces vary: add smudges, wear and dust that change roughness.",
                    None,
                )
            )
    return result


def review(found):
    """The findings of ``findings`` as plain sentences."""
    return [sentence for sentence, _ in findings(found)]


def where(texels, covers):
    """The masked layers a finding lies under, as a sentence to follow it, or ``""``.

    ``covers`` lists ``(name, mask)`` for the layers that divide the surface, bottom to top,
    each mask sampled on the texels the finding was measured on. A layer over the whole
    surface says nothing about where, and one that holds little of the finding is not named.
    """
    if texels is None or not texels.any():
        return ""
    held = []
    for name, mask in covers:
        inside = np.asarray(mask) >= COVERED
        if inside.mean() >= 0.999:
            continue
        share = float(inside[texels].mean())
        if share >= HOLDER:
            held.append((share, name))
    if not held:
        return ""
    held.sort(key=lambda item: -item[0])  # stable: the stack's order among equal shares
    names = [f"{name} ({share:.0%})" for share, name in held[:3]]
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f" It lies under {listed}."
