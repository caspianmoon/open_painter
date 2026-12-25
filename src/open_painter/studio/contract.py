"""The public tool table for paired assistants. Plain data: no Blender and no engine code."""

from .recipe import INPUT_SCHEMA as RECIPE


def obj(properties=None, required=()):
    return dict(
        type="object",
        properties=properties or {},
        required=list(required),
        additionalProperties=False,
    )


def text(description="", **options):
    return dict(type="string", **(dict(description=description) if description else {}), **options)


def number(low, high, description="", **options):
    return dict(
        type="number",
        minimum=low,
        maximum=high,
        **(dict(description=description) if description else {}),
        **options,
    )


def integer(low, high, description="", **options):
    return dict(number(low, high, description, **options), type="integer")


def choice(*values, **options):
    return dict(type="string", enum=list(values), **options)


def array(items, most, least=0, description=""):
    return dict(
        type="array",
        items=items,
        minItems=least,
        maxItems=most,
        **(dict(description=description) if description else {}),
    )


def fields(description):
    """Free-form values. The add-on checks each one against its own property definitions."""
    return dict(type="object", description=description)


NAME = text(minLength=1, maxLength=120)
ID = text(minLength=1, maxLength=160)
VECTOR = array(number(-1e6, 1e6), 3, 3)
PAIR = array(number(-1e6, 1e6), 2, 2)
BOOL = dict(type="boolean")
COLOR = text("sRGB hex color", pattern="^#[0-9a-fA-F]{6}$")
MAPS = (
    "NORMAL",
    "AO",
    "CURVATURE",
    "POSITION",
    "WORLD_NORMAL",
    "OBJECT_NORMAL",
    "MATERIAL_ID",
    "OBJECT_ID",
    "UV_ISLAND",
    "UV_BORDER",
    "THICKNESS",
    "MEAN_CURVATURE",
    "SELECTION",
    "BEVEL_NORMAL",
    "BEVEL_MASK",
)
CHANNELS = (
    "BASE_COLOR",
    "ROUGHNESS",
    "METALLIC",
    "NORMAL",
    "HEIGHT",
    "AO",
    "EMISSION",
    "OPACITY",
)
RESOLUTIONS = ("512", "1024", "2048", "4096", "8192")
TOPICS = (
    "workflow",
    "layer",
    "channel",
    "mask",
    "effect",
    "text",
    "mesh",
    "influence",
    "surface",
    "bake",
    "export",
    "stroke",
    "aging",
    "actions",
    "catalogs",
    "operations",
    "commands",
)
FRAME = obj(
    dict(
        origin=dict(VECTOR, description="World position of the decal center"),
        axis_u=dict(VECTOR, description="World direction of the artwork's right side"),
        axis_v=dict(VECTOR, description="World direction of the artwork's top"),
        extent=dict(PAIR, description="World width and height"),
        depth=number(1e-5, 1000, "Reach in front of and behind the decal plane"),
        softness=number(0, 0.5),
    ),
    ("origin", "axis_u", "axis_v", "extent"),
)
SHAPE = obj(
    dict(
        rect=array(number(-1, 2), 4, 4, "left, bottom, right, top in 0-1 artwork space"),
        polygon=array(array(number(-1, 2), 2, 2), 64, 3),
        ellipse=array(number(-1, 2), 4, 4, "center x, center y, radius x, radius y"),
        text=text(minLength=1, maxLength=200),
        font=text("Installed font name, such as 'DIN Condensed Bold'", maxLength=120),
        at=dict(PAIR, description="Text anchor: baseline position in 0-1 artwork space"),
        size=number(0.005, 2, "Text height as a fraction of the artwork height"),
        spacing=number(-0.5, 3, "Extra letter spacing as a fraction of the text size"),
        align=choice("LEFT", "CENTER", "RIGHT"),
        color=COLOR,
        opacity=number(0, 1),
        erase=dict(BOOL, description="Cut this shape out of the artwork below it"),
    )
)
OPERATION = dict(
    type="object",
    required=["op"],
    properties=dict(
        op=choice(
            "add_layer",
            "add_asset",
            "add_baked",
            "add_model_maps",
            "add_decal",
            "add_mask",
            "add_effect",
            "set",
            "move",
            "duplicate",
            "remove",
            "set_surface",
        )
    ),
    description="One edit. describe_fields topic 'operations' lists the fields of each op.",
)
# The exact shape of each edit_stack operation. The add-on validates against these.
OPERATIONS = {
    "add_layer": obj(
        dict(
            op=choice("add_layer"),
            id=ID,
            name=NAME,
            kind=choice("FILL", "FOLDER"),
            parent=ID,
            below=ID,
            above=ID,
            values=fields("Layer fields, such as blend_mode or opacity"),
            channels=fields(
                "Channel name to channel fields. On a fill layer only the listed channels are "
                "enabled, so a layer can change color alone."
            ),
        ),
        ("op", "id", "name"),
    ),
    "add_baked": obj(
        dict(
            op=choice("add_baked"),
            id=ID,
            name=NAME,
            maps=array(
                choice("NORMAL", "AO"),
                2,
                1,
                description="Left out: every one of the two that is baked",
            ),
            parent=ID,
            below=ID,
            above=ID,
        ),
        ("op", "id"),
    ),
    "add_model_maps": obj(
        dict(
            op=choice("add_model_maps"),
            id=ID,
            name=NAME,
            maps=array(
                choice("BASE_COLOR", "ROUGHNESS", "METALLIC", "NORMAL", "OPACITY", "EMISSION"),
                6,
                1,
                description="Which of the maps the model's own material brought. Left out: NORMAL, "
                "the relief that is not in the mesh. BASE_COLOR, ROUGHNESS, METALLIC and NORMAL "
                "together keep the artist's own look, to go on from it",
            ),
            parent=ID,
            below=ID,
            above=ID,
        ),
        ("op", "id"),
    ),
    "add_asset": obj(
        dict(
            op=choice("add_asset"),
            id=ID,
            asset=text(
                "Library ID from search_library, such as material:Worn Painted Metal",
                minLength=1,
                maxLength=160,
            ),
            name=NAME,
            parent=ID,
            below=ID,
            above=ID,
            seed=integer(0, 1000000, "Another seed gives another pattern of wear and grain"),
            scale=number(
                0.01,
                100,
                "How fine the grain and wear patterns are. Left out (1), they look as in the "
                "library on a model of any size; 2 makes them twice as fine, 0.5 twice as coarse",
            ),
            turn=number(
                -360,
                360,
                "Turn the grain and patterns counter-clockwise, in degrees: 90 makes wood grain "
                "or brushing that ran across a part run along it. A pattern mapped through the "
                "UVs turns alike on every island. Where the islands lie at different angles, "
                "author_material create_surface keeps one grain direction (axis_v) over the "
                "whole part",
            ),
            controls=fields(
                "Master control name to value, as search_library lists them: a #rrggbb color, "
                "an amount from 0 to 1, or a multiplier of the authored value"
            ),
            surface=dict(
                BOOL,
                description="Take the recipe's set-wide surface values too (anisotropy, coat, "
                "height distance). Left out, only the first material on an empty stack does.",
            ),
        ),
        ("op", "id", "asset"),
    ),
    "add_decal": obj(
        dict(
            op=choice("add_decal"),
            id=ID,
            name=NAME,
            parent=ID,
            below=ID,
            above=ID,
            frame=FRAME,
            art=array(SHAPE, 64, 1, "Shapes and text, bottom to top"),
            pixels=integer(
                32,
                2048,
                "Longest side of the artwork. Leave it out: the artwork is then drawn for the "
                "model's texels, and again when the set's resolution changes or an export is "
                "larger, which gives the cleanest edges",
            ),
            roughness=number(0, 1),
            metallic=number(0, 1),
            height=number(0, 1),
            opacity=number(
                0, 1, "Surface opacity under the artwork, such as 1 for a sticker on glass"
            ),
            glow=number(0, 1, "Emit the artwork's own colors at this strength, as a screen does"),
            values=fields("Layer fields"),
        ),
        ("op", "id", "name", "frame", "art"),
    ),
    "add_mask": obj(
        dict(
            op=choice("add_mask"),
            id=ID,
            layer=ID,
            name=NAME,
            group=ID,
            values=fields(
                "Mask fields. 'source' is required and decides which others are read: see "
                "describe_fields topic 'mask'. text, mesh and influence nest."
            ),
        ),
        ("op", "id", "layer", "values"),
    ),
    "add_effect": obj(
        dict(
            op=choice("add_effect"),
            id=ID,
            layer=ID,
            channel=choice(*CHANNELS),
            kind=NAME,
            values=fields("Filter fields"),
        ),
        ("op", "id", "layer", "channel", "kind"),
    ),
    "set": obj(
        dict(
            op=choice("set"),
            layer=ID,
            channel=choice(*CHANNELS),
            mask=ID,
            effect=ID,
            values=fields("Fields of the layer, or of the channel, mask or effect named here"),
            controls=fields(
                "Master controls of a smart material folder, name to value; get_material with "
                "that layer lists them with their current values"
            ),
        ),
        ("op", "layer"),
    ),
    "move": obj(
        dict(
            op=choice("move"),
            layer=ID,
            parent=dict(ID, minLength=0, description="Folder ID, or empty for the top level"),
            below=ID,
            above=ID,
        ),
        ("op", "layer"),
    ),
    "duplicate": obj(
        dict(op=choice("duplicate"), layer=ID, id=ID, name=NAME), ("op", "layer", "id")
    ),
    "remove": obj(
        dict(
            op=choice("remove"),
            layer=ID,
            mask=ID,
            channel=choice(*CHANNELS),
            effect=ID,
        ),
        ("op", "layer"),
    ),
    "set_surface": obj(
        dict(op=choice("set_surface"), values=fields("Surface fields, such as height_distance")),
        ("op", "values"),
    ),
}
STROKE = obj(
    dict(
        points=array(
            array(number(-1e6, 1e6), 4, 3),
            2000,
            1,
            "World positions with optional pressure. Each snaps to the nearest surface.",
        ),
        radius=number(0.0001, 10, "Scene units"),
        hardness=number(0, 1),
        opacity=number(0, 1),
        flow=number(0, 1),
        spacing=number(0.02, 2, "Fraction of the radius"),
        jitter=number(0, 1),
        blend=choice("PAINT", "ERASE"),
        color=COLOR,
        roughness=number(0, 1),
        metallic=number(0, 1),
        height=number(0, 1),
        ao=number(0, 1),
        opacity_value=number(0, 1, "Opacity channel, independent of brush opacity"),
        emission=COLOR,
        normal=array(number(0, 1), 3, 3, "Encoded tangent-space RGB, flat is [0.5, 0.5, 1]"),
    ),
    ("points", "radius"),
)


PATH_FIELDS = dict(
    points=array(
        array(number(-1e6, 1e6), 4, 3),
        512,
        2,
        "World XYZ, optional fourth value scales width from 0 to 4",
    ),
    radius=STROKE["properties"]["radius"],
    curve=choice("LINEAR", "SMOOTH"),
    closed=BOOL,
    pattern=choice("LINE", "DASHES", "DOTS"),
    pitch=number(2, 256, "Repeat distance in brush radii, default 8"),
    duty=number(0.01, 1, "Dash length as a fraction of pitch before round caps, default 0.5"),
    phase=number(0, 1, "Shift repeats by a fraction of the pitch"),
    offset=number(-64, 64, "Sideways distance in radii"),
    separation=number(0, 128, "Two parallel rows this many radii apart, 0 for a single row"),
    taper_start=number(0, 1, "Fraction of the open path to taper at the start"),
    taper_end=number(0, 1, "Fraction of the open path to taper at the end"),
)
PATH = obj(
    {
        **{k: v for k, v in STROKE["properties"].items() if k not in ("spacing", "jitter")},
        **PATH_FIELDS,
    },
    ("points", "radius"),
)


# Operators that work without a dialog, a file browser or the network, and what each one needs.
ACTIONS = {
    "geometry_effect": "SCENE",
    "graph_template": "SET",
    "layer_cache": "SET",
    "mask": "SET",
    "anchor": "SET",
    "module_insert": "SET",
    "module_update": "SET",
    "module_detach": "SET",
    "physical_scale": "SET",
    "scene_field_preset": "SET",
    "bake_doctor": "SCENE",
}


def tool(description, schema, *, grant="", read=False, destructive=False):
    return dict(
        description=description,
        inputSchema=schema,
        grant=grant,
        readOnly=read,
        destructive=destructive,
    )


# Grants are chosen in Blender before pairing. "ANY" needs at least one of SET or SCENE.
TOOLS = {
    "connection_status": tool(
        "Check whether the paired Blender is connected, what it allows and any running job.",
        obj(),
        read=True,
    ),
    "list_materials": tool(
        "List the local swatch materials and complete artist recipes. In 0.19+ pass just a preset key and overrides to preview_texture or create_texture.",
        obj(),
        read=True,
    ),
    "simulate_aging": tool(
        "Simulate a swatch material's age locally. Returns numerical condition and wear.",
        obj(dict(recipe=RECIPE), ("recipe",)),
        read=True,
    ),
    "preview_texture": tool(
        "Show a 256 px swatch in the artist's local Blender workshop. No pixels leave Blender.",
        obj(dict(recipe=RECIPE), ("recipe",)),
    ),
    "create_texture": tool(
        "Create a local seamless swatch: PBR PNGs, ORM, 16-bit height and an editable "
        ".openpaintmaterial. This does not follow a mesh. To texture a model, use "
        "create_texture_set, bake_maps and edit_stack.",
        obj(
            dict(
                recipe=RECIPE,
                apply_to_set=dict(
                    BOOL,
                    default=False,
                    description="Append a new editable folder in the authorized texture set. "
                    "Requires local opt-in.",
                ),
            ),
            ("recipe",),
        ),
    ),
    "inspect_scene": tool(
        "List the meshes the artist's scene shows, with size, place, UV maps and material slots, "
        "its collections, and every texture set with its assignments, baked maps and layer "
        "count. A game file often keeps the same asset several times in one place, each in a "
        "collection: the mesh to texture, lower levels of detail, a high-poly model to bake "
        "from and collision hulls, with all but the first hidden. Hidden meshes are counted "
        "per collection and listed on request.",
        obj(
            dict(
                collection=dict(
                    NAME, description="List only this collection's meshes, hidden or not"
                ),
                hidden=dict(
                    BOOL, default=False, description="Also list the meshes the scene hides"
                ),
                offset=integer(0, 1000000, default=0),
                limit=integer(1, 400, default=200),
            )
        ),
        grant="ANY",
        read=True,
    ),
    "create_texture_set": tool(
        "Create a texture set on meshes and make it the edited set. A mesh needs a UV map: pass "
        "unwrap true to give one to meshes that have none. The meshes' existing materials stay "
        "in the file.",
        obj(
            dict(
                name=NAME,
                resolution=choice(*RESOLUTIONS, default="1024"),
                objects=array(
                    obj(dict(name=NAME, slot=integer(0, 255, default=0)), ("name",)), 64, 1
                ),
                unwrap=dict(
                    BOOL,
                    default=False,
                    description="Give each listed mesh that has no UV map an automatic one: along "
                    "its marked seams if it has any, otherwise by face angle. Existing UV maps "
                    "never change. Tell the artist: automatic UVs are fine for a look, and hand-"
                    "made ones pack better for a shipped asset.",
                ),
                show=dict(
                    BOOL,
                    default=False,
                    description="Show a listed mesh that the artist's scene hides, with its "
                    "collection. A hidden mesh cannot be textured: Blender keeps nothing about it "
                    "current.",
                ),
            ),
            ("name", "objects"),
        ),
        grant="SCENE",
    ),
    "configure_texture_set": tool(
        "Choose the edited texture set, its resolution or its evaluator, say how large the "
        "model really is, or lay its meshes out together (pack, unwrap). LIVE draws the stack "
        "on the GPU at once. CPU is slower but needs far less memory: use it for deep stacks "
        "and for 4096 and up. Work at 1024 and export at 4096.",
        obj(
            dict(
                texture_set=ID,
                resolution=choice(*RESOLUTIONS),
                evaluation=choice("LIVE", "CPU"),
                metres_per_unit=number(
                    1e-6,
                    1e6,
                    "What one scene unit measures on the real object, in metres. Declare it "
                    "before author_material is given real sizes (period_m, height_m), an object "
                    "or part frame, or grain axes. Needs size_source",
                ),
                size_source=text(
                    "How you know the size, kept with the set: the artist said so, or a known "
                    "real length compared with inspect_scene, such as 'the barrel is 125 mm and "
                    "measures 0.125 units'",
                    minLength=3,
                    maxLength=300,
                ),
                pack=dict(
                    BOOL,
                    default=False,
                    description="Lay the UV islands of the set's meshes out together at one "
                    "texel density, in a new UV map on each mesh that Blender then renders with. "
                    "For meshes that were each laid out on their own and overlap one another, "
                    "as create_texture_set reports. Their own UV maps stay in the file. Do it "
                    "before the first bake and the first layer: both follow the layout.",
                ),
                unwrap=dict(
                    BOOL,
                    default=False,
                    description="Cut and flatten again the meshes whose UVs are stretched, as "
                    "create_texture_set reports: along the seams the artist marked, or by face "
                    "angle. The other meshes keep their islands, and all are laid out together "
                    "as pack does, in the same new UV map. Before the first bake and layer.",
                ),
            )
        ),
        grant="SCENE",
    ),
    "list_parts": tool(
        "List the separate parts (connected shells) of the set's meshes with world center and "
        "size, to decide what each one is made of. Of a mesh textured through some of its "
        "material slots, only the faces in those slots are parts. With islands, list the pieces "
        "the UV layout is cut into instead: artists cut it where a panel, a board or a sole "
        "ends, so an island often names what one part holds several of.",
        obj(
            dict(
                object=NAME,
                islands=dict(
                    BOOL,
                    default=False,
                    description="List UV islands, each with the part it is cut from",
                ),
                min_size=number(0, 1e6, "Skip parts whose largest side is smaller"),
                offset=integer(0, 1000000, default=0),
                limit=integer(1, 2000, default=500),
            )
        ),
        grant="ANY",
        read=True,
    ),
    "tag_parts": tool(
        "Name groups of parts. Each tag becomes a face attribute op_tag_<name> that a mask reads "
        "with source MESH and mesh {kind: ATTRIBUTE, attribute: op_tag_<name>}. Geometry and UVs "
        "do not change.",
        obj(
            dict(
                tags=array(
                    obj(
                        dict(
                            name=text(pattern="^[a-z0-9_]{1,40}$"),
                            rules=array(
                                obj(
                                    dict(
                                        object=text(
                                            "Object name. * stands for any run of characters "
                                            "and ? for one: *Knob* names every object with "
                                            "Knob in its name, and * names all",
                                            maxLength=120,
                                        ),
                                        parts=array(
                                            text("Part number or range, such as 12 or 4-9"), 4000
                                        ),
                                        islands=array(
                                            text(
                                                "UV island number or range, from list_parts "
                                                "with islands"
                                            ),
                                            4000,
                                        ),
                                        bounds_min=VECTOR,
                                        bounds_max=VECTOR,
                                        facing=dict(
                                            VECTOR, description="Keep faces toward this direction"
                                        ),
                                        angle=number(0, 180, "Degrees around facing", default=45),
                                        exclude=BOOL,
                                    ),
                                    ("object",),
                                ),
                                256,
                                1,
                                "Applied in order. Omit parts to select every part.",
                            ),
                        ),
                        ("name", "rules"),
                    ),
                    64,
                    1,
                )
            ),
            ("tags",),
        ),
        grant="SCENE",
    ),
    "bake_maps": tool(
        "Bake mesh maps from the model for edge wear, dirt, dust, runoff and gradients. They are "
        "baked at the set's resolution: use the size you will export, or thin parts pick up their "
        "neighbours in the UV layout. The set can go back to a smaller working size afterwards. "
        "CURVATURE marks edges, and every edge-wear and chip mask reads it: its edge width "
        "(settings mean_curvature_distance, in scene units) follows the model's size unless you "
        "set it, and the answer names it as edge_width. When the file holds a high-poly version "
        "of the model, name its meshes in sources: NORMAL and AO then carry its bevels, screws "
        "and engraving onto the game mesh. Runs as a job: follow it with job_status.",
        obj(
            dict(
                maps=array(choice(*MAPS), len(MAPS), 1),
                settings=fields("Bake fields; see describe_fields topic 'bake'"),
                sources=array(
                    obj(dict(name=NAME, target=NAME), ("name",)),
                    256,
                    description="High-poly meshes that NORMAL and AO are projected from, in "
                    "place of the set's own surface. With several meshes in the set, give each "
                    "source the target it covers (a mesh of the set); without targets every "
                    "source is projected onto every mesh. A source may be hidden in the "
                    "artist's scene. The choice stays for later bakes; an empty list bakes the "
                    "set's own meshes again. The other maps always come from the set's meshes.",
                ),
            ),
            ("maps",),
        ),
        grant="SCENE",
    ),
    "get_material": tool(
        "Read the edited set's layer stack and its texel density (texels per metre of surface "
        "at its resolution), or one layer with every changed field.",
        obj(dict(layer=ID)),
        grant="ANY",
        read=True,
    ),
    "search_library": tool(
        "Search the built-in library: 50 smart materials (complete layered materials with wear, "
        "dirt and grain that follow the model), single effects and modules. Each result names "
        "the mesh maps it needs and its master controls. Leave query empty to list a whole kind. "
        "Add one with edit_stack add_asset. A query also finds the named patterns that masks "
        "draw, such as grunge or scratches.",
        obj(
            dict(
                query=text(maxLength=200),
                kind=choice("material", "effect", "module"),
                asset_id=ID,
                limit=integer(1, 80, default=20),
            )
        ),
        grant="ANY",
        read=True,
    ),
    "describe_fields": tool(
        "List the fields, types, ranges and choices for a topic. Read 'workflow' first: it is "
        "the step-by-step way to a production-quality result and the checks to run before you "
        "call a model finished. Read 'operations' before edit_stack and 'commands' before "
        "author_material.",
        obj(dict(topic=choice(*TOPICS)), ("topic",)),
        read=True,
    ),
    "author_material": tool(
        "Apply high-level authoring commands: physically scaled surfaces with paint loss, bands, "
        "scene-aware masks and anchors. One atomic change. create_surface is the way to wood, "
        "cloth or brushed metal whose grain must run one way over a whole part, however its UV "
        "islands lie: give axis_v along the grain. Sizes in metres, object or part frames and "
        "grain axes need the model's real size first (configure_texture_set metres_per_unit and "
        "size_source). Library materials are added with edit_stack add_asset instead.",
        obj(
            dict(
                summary=text(minLength=1, maxLength=500),
                commands=array(dict(type="object", required=["op"]), 64, 1),
                scope=dict(ID, description="Limit the change to this folder"),
            ),
            ("summary", "commands"),
        ),
        grant="SET",
    ),
    "edit_stack": tool(
        "Build and edit the set's layer stack: add library smart materials (add_asset) and turn "
        "their master controls, show the baked normal and occlusion under them (add_baked), keep "
        "the maps the model came with (add_model_maps), add fill layers, folders, masks, filters, text and decals, and change any field. One "
        "atomic change: if any operation fails, nothing changes. New items take an id such as "
        "new:rust and keep that name for the session. add_asset, add_baked and master controls "
        "require Open Painter 0.20 or newer.",
        obj(
            dict(
                summary=text(minLength=1, maxLength=500),
                operations=array(OPERATION, 256, 1),
            ),
            ("summary", "operations"),
        ),
        grant="SET",
        destructive=True,
    ),
    "paint_strokes": tool(
        "Paint brush strokes on the surface of the model as editable vector strokes, on a new "
        "paint layer or as the mask of an existing layer.",
        obj(
            dict(
                id=dict(
                    ID,
                    description="New paint layer, such as new:drips, or an earlier one. With "
                    "mask_layer it names the painted mask instead, such as new:hand_mask",
                ),
                name=NAME,
                mask_layer=dict(ID, description="Paint a mask on this layer instead"),
                strokes=array(STROKE, 400, 1),
            ),
            ("id", "strokes"),
        ),
        grant="SET",
    ),
    "paint_paths": tool(
        "Create editable surface paths for seams, stitching, rivets or stripes. Use SMOOTH "
        "or LINEAR curves. Only supplied channels are painted, defaulting to base color. "
        "Returns stroke IDs for edit_path. Requires Open Painter 0.18 or newer.",
        obj(
            dict(
                id=dict(
                    ID,
                    description="new:alias or a paint destination an assistant made earlier. "
                    "With mask_layer it names the painted mask, such as new:stripe_mask",
                ),
                name=NAME,
                mask_layer=dict(ID, description="Draw a mask on this layer instead"),
                paths=array(PATH, 64, 1),
            ),
            ("id", "paths"),
        ),
        grant="SET",
    ),
    "edit_path": tool(
        "Reshape or restyle one path an assistant drew and the artist has not changed, preserving "
        "its brush and channels. Omitted settings stay unchanged. Returns the resulting path. "
        "Requires Open Painter 0.18 or newer.",
        obj(dict(stroke=ID, changes=obj(PATH_FIELDS)), ("stroke", "changes")),
        grant="SET",
    ),
    "measure_material": tool(
        "Measure channels on assigned UV texels in Blender, optionally compare with a layer or "
        "folder hidden. Reports mask coverage before layer opacity, channel statistics (linear "
        "luminance for colors, tilt for normals) and fraction changed by more than 1/255. "
        "With BASE_COLOR, ROUGHNESS or METALLIC it also returns checks: what a physically based "
        "review finds (base color too dark or too bright, dim bare metal, metallic that is "
        "neither metal nor not, flat roughness), each with the share of the surface it covers "
        "and the masked top-level layers it lies under. Requires See its renders, ticked in "
        "Blender, and Open Painter 0.18 or newer.",
        obj(
            dict(
                channels=array(choice(*CHANNELS), 8, 1),
                layer=ID,
                bounds=array(number(0, 1), 4, 4, "UV left, bottom, right, top"),
                size=choice("128", "256", "512", default="256"),
            ),
            ("channels",),
        ),
        grant="ANY",
        read=True,
    ),
    "weather_relief": tool(
        "Follow painted or procedural height and normal detail with an editable folder for "
        "rim wear, recess deposits and AO. Publishes the stack through the source layer. "
        "No mesh bake needed. Requires Open Painter 0.18 or newer.",
        obj(
            dict(
                layer=ID,
                finish=choice("STEEL", "BRASS", "COPPER", "LEATHER", "CERAMIC", "STONE"),
                radius=number(0.5, 16, "Reach in texture pixels, default 3"),
                wear=number(0, 1),
                deposit=number(0, 1),
                occlusion=number(0, 1),
                fine=number(0, 1, "Balance broad edges with fine ones"),
                breakup=number(0, 1),
                seed=integer(0, 1000000),
            ),
            ("layer",),
        ),
        grant="SET",
    ),
    "aging_timeline": tool(
        "Inspect the set's current simulated history at up to twelve dates without editing. "
        "Returns physical and art-directed amounts. To control custom layers use edit_stack "
        "with a GENERATOR mask, generator AGE and age_signal set to an outcome key. "
        "Requires Open Painter 0.18 or newer.",
        obj(dict(years=array(number(0, 200), 12, 1, "Dates between birth and the current age"))),
        grant="SET",
        read=True,
    ),
    "age_material": tool(
        "Build one complete, physically simulated material and age it: a substrate, its primer, "
        "paint and top coat, then years of climate, use and care. It makes an editable Material "
        "Aging folder on top of the stack that covers everything under it, so it replaces the "
        "look of the layers below rather than weathering them: set material, paint and "
        "paint_color to what the part is. To keep other parts as they are, move the folder into "
        "a part's folder or give it a MESH mask with edit_stack. A set holds one aging folder; "
        "calling this again re-drives it.",
        obj(
            dict(
                action=choice("APPLY", "REBUILD", "REMOVE", default="APPLY"),
                settings=fields("Aging fields; see describe_fields topic 'aging'"),
            )
        ),
        grant="SET",
    ),
    "run_action": tool(
        "Run another Open Painter action on a layer, mask or object: geometry effects such as "
        "moss, rust flakes and welds, graph templates, modules, anchors, layer caches, scene "
        "field presets, physical scale and the bake check.",
        obj(
            dict(
                action=choice(*ACTIONS),
                layer=ID,
                mask=ID,
                object=NAME,
                values=fields("The action's fields; see describe_fields topic 'actions'"),
            ),
            ("action",),
        ),
        grant="SET",
        destructive=True,
    ),
    "render_view": tool(
        "Render the textured model from any side, or show one finished channel (map), one baked "
        "mesh map (baked), where one layer applies (mask_layer) or which faces a tag names (tag). "
        "Those four are drawn flat in UV space, with statistics; with on_model they are drawn on "
        "the model from the view you ask for, which shows where on the model a mask, a tag or a "
        "bake lands. Returns the picture when the "
        "artist allows previews to be shared; otherwise it stays on their computer. The picture "
        "shows the edited set's meshes and whatever else the artist's scene renders; hidden "
        "copies of the model and high-poly bake sources are left out, and left_out counts "
        "them. Look at every render critically, and move the camera close (location and "
        "target) to check detail: a wide shot hides flat roughness and soft edges. CYCLES is "
        "slower and closest to a final frame.",
        obj(
            dict(
                view=choice(
                    "FRONT",
                    "BACK",
                    "LEFT",
                    "RIGHT",
                    "TOP",
                    "FRONT_RIGHT",
                    "FRONT_LEFT",
                    "BACK_RIGHT",
                    "BACK_LEFT",
                    default="FRONT_RIGHT",
                ),
                location=VECTOR,
                target=VECTOR,
                lens=number(8, 300, default=50),
                width=integer(128, 1600, default=960),
                height=integer(128, 1600, default=960),
                lighting=choice(
                    "LOOKDEV",
                    "STUDIO",
                    "DAYLIGHT",
                    "OVERCAST",
                    default="LOOKDEV",
                    description="LOOKDEV lights with a studio environment, so metal and gloss "
                    "show real reflections: use it to judge materials. A glossy surface seen "
                    "at a low angle reflects that bright studio and looks paler than its base "
                    "color: judge colors under STUDIO or in the flat map",
                ),
                engine=choice("EEVEE", "CYCLES", default="EEVEE"),
                samples=integer(1, 512, default=32),
                ground=dict(BOOL, default=True),
                hide=array(
                    NAME,
                    64,
                    description="Objects or whole collections to leave out of the picture, by name",
                ),
                map=choice(*CHANNELS),
                baked=choice(*MAPS),
                mask_layer=dict(ID, description="Show this layer's mask in white"),
                tag=text(
                    pattern="^[a-z0-9_]{1,40}$",
                    description="Show the faces this tag names (tag_parts) in white",
                ),
                on_model=dict(
                    BOOL,
                    default=False,
                    description="Draw the map, baked map, mask or tag on the set's meshes from "
                    "view or location, unlit, in place of the flat UV picture. Check every tag "
                    "and every mask that follows the model's shape this way before building on it",
                ),
            )
        ),
        grant="ANY",
    ),
    "export_textures": tool(
        "Export the set's finished maps to the artist's Open Painter folder. Runs as a job.",
        obj(
            dict(
                preset=choice(
                    "BLENDER",
                    "UNREAL",
                    "UNITY",
                    "GODOT",
                    "GLTF",
                    "UNITY_URP",
                    "UNITY_HDRP",
                    "CUSTOM",
                    default="BLENDER",
                ),
                resolution=choice("SET", *RESOLUTIONS, default="SET"),
                settings=fields("Export fields; see describe_fields topic 'export'"),
                editable=dict(
                    BOOL, default=True, description="Also save the stack as .openpaintmaterial"
                ),
            )
        ),
        grant="ANY",
    ),
    "job_status": tool(
        "Check the job that is running, or read the result of the last one. A request that "
        "answered at once has no job: its answer was the result.",
        obj(),
        read=True,
    ),
    "undo_change": tool("Undo this session's last change to the stack.", obj(), grant="SET"),
}


# What a client shows a person for each tool, beside its name.
TITLES = {
    "connection_status": "Check the connection",
    "list_materials": "List Workshop materials",
    "simulate_aging": "Simulate aging",
    "preview_texture": "Preview a swatch",
    "create_texture": "Create a swatch material",
    "inspect_scene": "Inspect the scene",
    "create_texture_set": "Create a texture set",
    "configure_texture_set": "Configure the texture set",
    "list_parts": "List mesh parts",
    "tag_parts": "Tag mesh parts",
    "bake_maps": "Bake mesh maps",
    "get_material": "Read the layer stack",
    "search_library": "Search the material library",
    "describe_fields": "Read the guide and fields",
    "author_material": "Propose material layers",
    "edit_stack": "Edit the layer stack",
    "paint_strokes": "Paint strokes",
    "paint_paths": "Paint along paths",
    "edit_path": "Edit a painted path",
    "measure_material": "Measure and check the material",
    "weather_relief": "Weather the relief",
    "aging_timeline": "Plan an aging timeline",
    "age_material": "Age the material",
    "run_action": "Run an Open Painter action",
    "render_view": "Render the model",
    "export_textures": "Export textures",
    "job_status": "Check a running job",
    "undo_change": "Undo the last change",
}


def public():
    """What the relay publishes. The grant names stay in the add-on, which enforces them."""
    return {
        name: dict(
            title=TITLES[name],
            **{key: spec[key] for key in ("description", "inputSchema", "readOnly", "destructive")},
        )
        for name, spec in TOOLS.items()
    }


def check(value, spec, path="arguments"):
    """Validate arguments, filling in defaults. Independent of the relay's own check."""
    import math
    import re

    kind = spec.get("type")
    if kind == "object":
        if type(value) is not dict:
            raise ValueError(f"{path}: expected an object")
        known = spec.get("properties")
        closed = spec.get("additionalProperties") is False
        missing = set(spec.get("required", ())) - value.keys()
        unknown = set(value) - set(known or ()) if closed else set()
        if missing or unknown:
            raise ValueError(
                f"{path}: "
                + "; ".join(
                    label + ", ".join(sorted(names))
                    for label, names in (("missing ", missing), ("unknown field ", unknown))
                    if names
                )
            )
        result = dict(value)
        for key, item in (known or {}).items():
            if key in value:
                result[key] = check(value[key], item, f"{path}.{key}")
            elif "default" in item:
                result[key] = item["default"]
        return result
    if kind == "array":
        if type(value) is not list or not spec.get("minItems", 0) <= len(value) <= spec["maxItems"]:
            raise ValueError(
                f"{path}: expected {spec.get('minItems', 0)} to {spec['maxItems']} items"
            )
        return [check(item, spec["items"], f"{path}[{i}]") for i, item in enumerate(value)]
    if kind == "string":
        if type(value) is not str or "\x00" in value:
            raise ValueError(f"{path}: expected text")
        if "enum" in spec:
            if value not in spec["enum"]:
                raise ValueError(f"{path}: choose one of {', '.join(spec['enum'])}")
        elif not spec.get("minLength", 0) <= len(value) <= spec.get("maxLength", 4000):
            raise ValueError(f"{path}: wrong text length")
        if "pattern" in spec and not re.fullmatch(spec["pattern"].strip("^$"), value):
            raise ValueError(f"{path}: wrong format")
        return value
    if kind == "boolean":
        if type(value) is not bool:
            raise ValueError(f"{path}: expected true or false")
        return value
    if kind in ("number", "integer"):
        if type(value) not in ((int,) if kind == "integer" else (int, float)):
            raise ValueError(f"{path}: expected a{'n integer' if kind == 'integer' else ' number'}")
        if not math.isfinite(value) or not spec["minimum"] <= value <= spec["maximum"]:
            raise ValueError(f"{path}: outside {spec['minimum']} to {spec['maximum']}")
    return value
