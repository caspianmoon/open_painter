"""Stable on-disk identifiers and ownership markers."""

VERSION = "0.20.0"
# Keep the first five enum positions stable for existing .blend projects.
BLEND_ITEMS = [
    (key, label, "")
    for key, label in (
        ("NORMAL", "Normal"),
        ("MULTIPLY", "Multiply"),
        ("ADD", "Linear Dodge (Add)"),
        ("SUBTRACT", "Subtract"),
        ("OVERLAY", "Overlay"),
        ("DIVIDE", "Divide"),
        ("DARKEN", "Darken (Min)"),
        ("LIGHTEN", "Lighten (Max)"),
        ("DIFFERENCE", "Difference"),
        ("EXCLUSION", "Exclusion"),
        ("SCREEN", "Screen"),
        ("LINEAR_BURN", "Linear Burn"),
        ("COLOR_BURN", "Color Burn"),
        ("COLOR_DODGE", "Color Dodge"),
        ("SOFT_LIGHT", "Soft Light"),
        ("HARD_LIGHT", "Hard Light"),
        ("VIVID_LIGHT", "Vivid Light"),
        ("LINEAR_LIGHT", "Linear Light"),
        ("PIN_LIGHT", "Pin Light"),
        ("DISABLE", "Disable"),
        ("HUE", "Hue"), ("SATURATION", "Saturation"), ("COLOR", "Color"), ("LUMINOSITY", "Luminosity"),
        ("NORMAL_COMBINE", "Normal Combine"), ("RNM", "Reoriented Normal Mapping"),
        ("NORMAL_ADD", "Additive Normal"), ("NORMAL_REPLACE", "Replace Normal"),
    )
]
OWNER = "open_painter_managed"
CHANNELS = ("BASE_COLOR", "ROUGHNESS", "METALLIC", "NORMAL", "HEIGHT", "AO", "EMISSION", "OPACITY")
CHANNEL_LABELS = dict(
    zip(CHANNELS, ("BaseColor", "Roughness", "Metallic", "Normal", "Height", "AO", "Emission", "Opacity"))
)
CHANNEL_ITEMS = [(c, CHANNEL_LABELS[c], "") for c in CHANNELS]
RESOLUTIONS = [(str(n), str(n), f"{n} × {n} pixels") for n in (512, 1024, 2048, 4096, 8192)]
# The most cells a pattern may repeat across one UV tile, or per scene unit when it is triplanar.
# A prop at real size is a fraction of a unit across: half a millimetre of grain is 2,000 cells.
PATTERN_CELLS = 100_000
# Generators that read the baked edge maps (or live edges): Edge Size and Edge Width shape them.
EDGE_GENERATORS = frozenset({"EDGE_WEAR", "WORN_EDGES", "CHIPS"})
# Generators that break up over the surface instead of over the texture. They depend on where the
# mesh is, like a triplanar pattern, and continue around a UV seam or a sharp edge.
SURFACE_GENERATORS = frozenset({"WORN_EDGES"})
DEFAULTS = {
    "BASE_COLOR": (0.5, 0.5, 0.5, 1),
    "ROUGHNESS": (0.5, 0.5, 0.5, 1),
    "METALLIC": (0, 0, 0, 1),
    "NORMAL": (0.5, 0.5, 1, 1),
    "HEIGHT": (0.5, 0.5, 0.5, 1),
    "AO": (1, 1, 1, 1),
    "EMISSION": (0,0,0,1),
    "OPACITY": (1,1,1,1),
}
