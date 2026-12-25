"""Which fields each kind of mask reads.

Every mask is the same property group, so a field its source never reads can be written and then
does nothing: a NOISE mask told to draw SCRATCHES with a triplanar projection stays soft noise in
UV space. Nobody sees that in a value or in an error, only in a picture that looks wrong. Such
fields are refused, with what to use instead.
"""

from .values import ToolError

EVERY = {"name", "enabled", "operation", "invert", "black", "white", "strength"}
PLACED = {"projection", "triplanar_hardness", "tiling", "scale", "rotation", "offset"}
SIZED = {"noise_scale", "units", "feature_size", "seed"}
METRIC = {
    "material_mapping_version", "material_period_m", "material_meters_per_unit", "material_frame",
    "material_origin", "material_axis_u", "material_axis_v", "period_m",
}  # fmt: skip
READS = dict(
    PROCEDURAL={"procedural", "chip_radius_m"} | SIZED | PLACED | METRIC,
    FILL={"image", "filtering", "material_image_extent_m"} | PLACED | METRIC,
    NOISE=SIZED,
    GENERATOR={
        "generator", "amount", "contrast", "noise_strength", "id_color", "age_signal",
        "edge_size", "edge_width", "edge_source", "influence",
        "detail_height_anchor", "detail_normal_anchor", "detail_height_strength",
        "detail_normal_strength", "detail_radius", "detail_fine",
    } | SIZED,
    BAKED={"map_type"},
    MESH={"mesh"},
    TEXT={"text"},
    SCENE={"influence"},
    REFERENCE={
        "reference_layer", "reference_mask", "reference_channel", "reference_stage",
        "reference_anchor",
    },
    FILTER={"effect"},
    GRAPH={"node_group"},
    GROUP=set(),
    ANCHOR=set(),
)  # fmt: skip
# What the generators that look alike by name really draw; the catalogs list only their maps.
GENERATORS = dict(
    WORN_EDGES="Edge wear as it happens: chips of uneven depth that leave stretches of an edge "
    "alone and run on around UV seams. With AO baked it stays out of inner corners. amount is how much of the edges is worn and how deep. "
    "contrast 6 to 8 breaks a coat off in torn flakes, 2 to 2.5 rubs it thin. noise_strength 1 "
    "is natural, 0 an even band. feature_size with units PHYSICAL is the size of a flake. Two "
    "masks with one seed, feature_size and contrast draw the same flakes, so the one with the "
    "higher amount encloses the other: give primer .05 to .1 more than the bare metal over it "
    "and it shows as a ring around the metal.",
    CAVITY_DIRT="Dirt where things meet. contrast about 1.2 keeps it in the corners; 3 and more "
    "greys whole faces that are only a little shaded.",
    POSITION="Height on the model. With amount 0.5 and contrast 1 it is 0 at the lowest point and 1 "
    "at the highest. invert comes after the levels, so mud on the lowest fifth is black 0, white "
    "0.2, invert true. Break its upper end up with a PROCEDURAL mask, or it looks like a tide line.",
    WORLD_NORMAL="How far a face looks up. With amount 0.5 and contrast 1 it is 1 on level faces, "
    "0.7 on a 45 degree slope and 0 on upright and hanging ones. For dust use black 0.6, white 0.95.",
    EDGE_WEAR="An even line along every edge, for trim or a machined bevel. As wear it looks "
    "drawn on: use WORN_EDGES.",
    CHIPS="The same even line broken into cells. For chipped paint use WORN_EDGES.",
    SCRATCHES="Short straight sticks of one width. For scratches use source PROCEDURAL with "
    "FINE_SCRATCHES, or DRAG_SCRATCHES when they all run one way.",
)
INSTEAD = dict(
    PROCEDURAL="black and white set how much of the pattern shows and how sharply it ends.",
    NOISE="It is plain soft noise in UV space. For a named pattern, or one that crosses UV "
    "seams, use source PROCEDURAL.",
    GENERATOR="It follows the mesh maps, and WORN_EDGES breaks up by itself. To gather it in "
    "places or break it up with a named pattern, add a PROCEDURAL mask with operation MULTIPLY.",
    FILL="It draws an image. For a named pattern use source PROCEDURAL.",
    BAKED="It shows one baked map as it is: black, white and invert shape it.",
)


def check(source, values, path="values"):
    """Refuse the fields of ``values`` that a mask with this source never reads."""
    if type(values) is not dict or source not in READS:
        return
    known = EVERY.union(*READS.values())
    idle = sorted(name for name in values if name in known - EVERY - READS[source])
    if idle:
        raise ToolError(
            f"{path}: a {source} mask does not read {', '.join(idle)}. "
            + INSTEAD.get(
                source, f"It reads {', '.join(sorted(READS[source])) or 'no field of its own'}."
            )
        )


def described():
    """The same table for describe_fields: what each source reads besides the common fields."""
    return dict(every_mask=sorted(EVERY), **{key: sorted(names) for key, names in READS.items()})
