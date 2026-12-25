"""How a paired assistant gets from a bare model to a production-quality texture set.

Plain data: no Blender and no engine code. ``describe_fields`` returns it for the topic
``workflow``. It names tools and fields exactly as the contract does, and its numbers are the
ones the tools themselves check and report.
"""

WORKFLOW = dict(
    goal=(
        "A texture set a AAA studio would ship: every part reads as a real material from one "
        "metre and from ten centimetres, its wear tells where the object has been, and the maps "
        "are physically plausible. Flat colors with a little noise are a blockout, not a result. "
        "Everything you make is an ordinary editable layer: the artist can change or undo it."
    ),
    steps=[
        dict(
            step="1. Look",
            do="connection_status, then inspect_scene. Note the model's real size: it decides "
            "the working resolution. A game file often holds the model several times: the mesh "
            "to texture, lower levels of detail, a high-poly version and collision hulls, most "
            "of them in hidden collections. inspect_scene lists what the scene shows and names "
            "the collections; inspect_scene with collection lists a hidden one. Texture the "
            "shown, most detailed game mesh (often named LOD0) and keep the high-poly for the "
            "bake. render_view once to learn its shapes. Ask the artist what the object is, "
            "how old it is and where it has been, unless they said.",
        ),
        dict(
            step="2. Set up",
            do="create_texture_set on the meshes to texture (unwrap true only for meshes "
            "without UVs). Read its uv_warnings and mend the layout before anything is baked: "
            "stretched UVs (a box scaled from a cube keeps the cube's layout) are cut and "
            "flattened again by configure_texture_set {unwrap: true}, and meshes that were "
            "each laid out on their own overlap one another until configure_texture_set "
            "{pack: true} lays them out together. Read its texel_density: when it carries "
            "advice, follow it before "
            "judging any detail. At the export size most game assets want about 512 texels "
            "per metre, first-person and hero assets about 1024, and something held up to the "
            "camera several thousand, all at one density across the model; give groups of "
            "parts their own texture sets when one set cannot reach that. A part thinner than "
            "a texel (its thickness times texels_per_metre is under 1) or buried inside "
            "another shows no texture and still takes its share: leave such parts out of the "
            "set, or give them a small set of their own, and tell the artist. "
            "Say how large the model really is once you know (configure_texture_set "
            "metres_per_unit and size_source): real sizes and grain directions need it. "
            "list_parts, then tag_parts: one tag per group of parts that is one material (body, "
            "grip, glass, fasteners). When one shell holds several materials, list_parts "
            "{islands: true} names the pieces its UV layout is cut into, and artists cut it "
            "where a panel or a board ends: use an islands rule. Bounds and facing rules take "
            "whole faces, so they leave a ragged edge across large ones. A rule's object can be "
            "a pattern (*_Latch*), and parts and islands take ranges. "
            "Then look at every tag on the model: render_view {tag: <name>, on_model: true} "
            "draws it white. Build nothing on a tag you have not seen there.",
        ),
        dict(
            step="3. Bake",
            do="bake_maps with AO, CURVATURE, POSITION and WORLD_NORMAL (add THICKNESS for "
            "cloth and wax). Smart materials read them to put wear on edges, dirt in recesses "
            "and dust on top. When the file holds a high-poly version, add NORMAL and pass "
            "sources, each high-poly mesh with the set mesh it covers as target: NORMAL and AO "
            "then carry its bevels, screws and engraving onto the game mesh. baked_from in the "
            "answer says how far the sources stand from the meshes and warns when the cage or "
            "the ray reach cuts detail off. Then edit_stack {op: add_baked, id: new:baked} "
            "once: it puts the baked NORMAL and AO under every material. Without it they only "
            "feed masks, and the model shows none of the baked detail. A finished model often "
            "keeps its finest relief in a normal map of its own instead: when create_texture_set "
            "lists NORMAL under model_maps, add {op: add_model_maps, id: new:own} too, and let "
            "wear and dirt follow it with detail_normal_anchor: new:own in their masks. Maps are baked at the "
            "set's resolution, so bake after choosing the working size. CURVATURE marks edges "
            "about 1.25% of the model's size wide (edge_width in the answer). When wear covers "
            "whole faces the edge is too wide; when it is hairline and broken, too narrow: "
            "bake again with settings mean_curvature_distance. run_action bake_doctor lists "
            "problems in the mesh and UVs. Look at the bake once before a material reads it: "
            "render_view {baked: AO, on_model: true} draws it on the model.",
        ),
        dict(
            step="4. Block in materials",
            do="One folder per tag: edit_stack add_layer kind FOLDER, add_mask on it with "
            "values {source: MESH, mesh: {kind: ATTRIBUTE, attribute: op_tag_<name>}}, then "
            "add_asset with parent set to that folder. search_library kind material lists the "
            "50 smart materials with their master controls: pass controls in add_asset to set "
            "colors and amounts. Several folders fit in one edit_stack call. Start from the "
            "library material nearest the real thing; do not rebuild one from plain fills. "
            "Patterns and relief are sized to the model for you; add_asset scale 2 makes grain "
            "twice as fine. Look which way grain and brushing run: along the board, the barrel "
            "or the blade. add_asset turn 90 turns them, on every UV island alike; when the "
            "islands lie at different angles, build the wood or brushed metal with "
            "author_material create_surface (describe_fields topic commands), which follows the "
            "real part. Work from big to medium to small: render, and fix the big read "
            "first. Are the materials right and readable from a distance, do neighbours "
            "separate in value and gloss?",
        ),
        dict(
            step="5. Tell the story",
            do="Make it this object, not a sample. Tune each material's wear with edit_stack "
            "set {layer: <the smart material folder>, controls: {...}}; get_material with that "
            "layer lists its controls and current values. Then add what no control gives: what "
            "shows under worn paint (set the base layer's color inside the material: steel, "
            "brass or primer), grime in recesses, dust and fade on top faces, streaks below "
            "seams, polish where hands go. Use add_asset with effects (search_library kind "
            "effect; an effect shows as much as its mask's amount lets it, so look at it and "
            "turn it down when it buries the material; when dirt or wear still lies thinly over "
            "open faces, raise its mask's black level so only its strongest places stay), "
            "GENERATOR masks on your own fills, "
            "paint_strokes for single marks and "
            "add_decal for labels and numbers, placed under the wear so they chip with the "
            "paint. For grain, scratches or stains of your own, give a fill a mask with source "
            "PROCEDURAL, a pattern (describe_fields topic catalogs), projection TRIPLANAR, "
            "units PHYSICAL and feature_size, the width of one cell in scene units: on "
            "something hand-held about half a millimetre for grain, one or two centimetres for "
            "scratches, two to five for stains. A high black level leaves only a few crisp "
            "marks. Read patterns in the answer: it says how large each pattern came out here, "
            "in texels too. Source NOISE is nothing but soft blobs. "
            "Dust, mud and patina are patches with soft edges, never one even film: multiply "
            "their mask by a CLOUD pattern a few centimetres wide, black and white 0.3 apart. "
            "Break up generated wear with a few hand-placed marks so it does not look "
            "generated. Keep weathering that spans materials (dust, grime, streaks) in one "
            "folder on top, so the artist can turn it down in one place. Keep it motivated: "
            "three strong details beat thirty faint ones.",
        ),
        dict(
            step="6. Edges and scratches",
            do="They give a generated texture away first. Worn edges are a GENERATOR mask "
            "WORN_EDGES, never an even line: amount 0.2 to 0.35 on something used, contrast 6 to "
            "8 where paint breaks off and 2 to 2.5 where hands rub metal or plastic smooth, units "
            "PHYSICAL and feature_size the size of a flake, three to eight millimetres on "
            "something hand-held. The baked band suits the body of the model: on straps, rims "
            "and levers set edge_size 0 to 0.5, or it reads as an outline. The open edge of a "
            "sheet has no curvature to find: wear it with paint_strokes along it as the layer's "
            "mask, points just outside the surface, and read landed_on in the answer. Forged and "
            "cast metal does not chip, its crests polish. Paint chips to primer before it chips "
            "to metal: a primer layer with the same mask and seed and an amount 0.05 to 0.1 "
            "higher, under the bare metal, shows as a ring around it. Scratches are the pattern FINE_SCRATCHES, or "
            "DRAG_SCRATCHES where everything slides one way, in cells of about 3 percent of the "
            "object. Leave their levels alone and put them mostly in ROUGHNESS: most scratches "
            "only show when light grazes them. A second mask with cells two to three times as "
            "large, black near 0.12 and white near 0.6 leaves a few deep ones, and only those cut "
            "into HEIGHT and show what lies below. A higher black cuts them into dashes. Multiply wear "
            "and scratches by a CLOUD pattern (black 0.36, white 0.64) several times their size, "
            "so they gather where the object is held, set down and slid, and other places stay "
            "clean. Coats are thin: a height step of 0.01 to 0.015 reads as the edge of a chip, "
            "0.05 as embossing.",
        ),
        dict(
            step="7. Add relief",
            do="Seams, stitches, rivets and panel lines with paint_paths (height below 0.5 cuts "
            "in, above raises), then weather_relief on that layer so edges catch wear and "
            "recesses hold dirt. set_surface height_distance is how deep relief reads, in "
            "scene units: a new set starts at 2.5% of the model's size.",
        ),
        dict(
            step="8. Review like an art director",
            do="render_view from two opposite sides, then close on each hero area (location and "
            "target a few part-sizes away). Show map ROUGHNESS and map BASE_COLOR flat. Run "
            "measure_material with BASE_COLOR, ROUGHNESS and METALLIC and fix every line under "
            "checks. When wear or dirt lands in the wrong place, render_view {mask_layer: "
            "<layer id>, on_model: true} shows where that layer applies. Compare with the "
            "reference part by part when there is one. Fix, render again, and only then show "
            "the artist. Say plainly what is still weak.",
        ),
        dict(
            step="9. Deliver",
            do="export_textures with the engine's preset and the resolution to ship. UNREAL, "
            "GODOT and GLTF pack occlusion, roughness and metallic into one map. UNITY writes "
            "metallic with smoothness in its alpha and occlusion apart, UNITY_URP likewise and "
            "UNITY_HDRP one mask map. The export evaluates the "
            "stack at that size and leaves the working size alone. Read its note: when the "
            "baked maps are smaller than the export, bake them at that size and export again. "
            "Tell the artist the folder. The editable stack is saved beside the maps.",
        ),
    ],
    quality=[
        "Base color of anything that is not bare metal stays between sRGB 30 (#1e1e1e) and "
        "sRGB 240. Black paint, rubber and leather are about #1e1e1e to #323232, never #000000. "
        "No painted-in shadows or highlights.",
        "Metallic is 0 or 1. Bare metal is 1 with a bright base color, sRGB 180 to 255: iron "
        "about #c0bdba, aluminium #f5f6f6, brass #e5c78b, copper #fbd8b8, gold #ffdc9d. Paint, "
        "rust, dirt, plastic and oxide are 0: painted, rusted or blued metal is not metal. Dull or "
        "darken metal with a layer on top, not by lowering its base color. In-between values "
        "belong only to thin transitions and to dusty or corroded metal: a film of grime over "
        "steel reads 0.7 to 0.9, and measure_material reports a quarter of the surface between "
        "0.3 and 0.7, with the folders it lies under. So leave METALLIC out of the channels of "
        "oil, soot, stains and light grime on metal, and give tarnish over a whole part 0.8: at 0 "
        "their soft edges turn the metal pale grey, an outline around every stain. Rust and caked "
        "dirt are 0, with a crisp mask.",
        "Roughness carries the material. One value across a surface reads as plastic: as a "
        "rule of thumb measure_material ROUGHNESS should show p05 and p95 at least 0.08 apart "
        "on anything used, with broad soft variation and fine breakup together.",
        "Three scales of variation on every large surface: broad (fade, staining, color shift "
        "across the part), medium (scratches, drips, patches) and fine (grain, pores, dust).",
        "Wear follows use. Convex edges and corners lose paint first; recesses and undersides "
        "keep dirt; top faces collect dust; water leaves streaks downward; hands polish. Wear "
        "that is even everywhere reads as a filter.",
        "No edge carries an even outline: chips have torn borders and many sizes, and whole "
        "stretches are untouched. Scratches differ in length, depth and direction, lie in bundles, "
        "stop where a part ends, and most are too faint to see head-on.",
        "Neighbouring materials differ in at least two of color, roughness and relief, so parts "
        "separate even in a grey render.",
        "Detail survives the close-up: judge grain, text and wear edges in a render where the "
        "part fills the frame, at 2048 or more.",
        "The result matches the brief, the object's age and its place. A new object still has "
        "fingerprints and dust; an old one is not damaged evenly.",
    ],
    pitfalls=[
        "Work at 1024 on the live evaluator: an edit and its picture take a second or two. It "
        "keeps every layer on the GPU, so a stack of 30 or more layers needs several gigabytes "
        "at 2048 and far more at 4096. Before raising the resolution of a deep stack, set "
        "configure_texture_set evaluation CPU: a picture after an edit then takes a minute or "
        "more, and is exact.",
        "age_material builds one complete simulated material over the whole set. It hides the "
        "layers below unless you move its folder into a part's folder or give it a MESH mask.",
        "A smart material needs its mesh maps: search_library lists them under needs_maps, and "
        "add_asset says which are missing.",
        "Change a smart material through its master controls first. To change one layer inside "
        "it, find its id with get_material and use edit_stack set {layer, channel: BASE_COLOR, "
        "values: {color: '#rrggbb'}}.",
        "A fill layer you add covers the whole set unless it has a mask or sits in a masked "
        "folder.",
        "Layers are listed bottom to top; a later layer covers an earlier one.",
        "Automatic UVs (unwrap true) are fine for a look and for stills. Tell the artist that a "
        "shipped game asset wants hand-made UVs: fewer, larger islands pack tighter and mip "
        "cleanly.",
        "create_texture makes a seamless swatch that does not follow the mesh. On a model, use "
        "the library and the mesh maps instead.",
        "One request at a time. A bake, render or export that takes long answers with status "
        "Running: poll job_status until it finishes.",
        "undo_change takes back your last change to the layers. The artist can also undo every "
        "change in Blender with Ctrl+Z.",
        "You cannot change content the artist painted or locked, nor hide, fade, mask, filter or "
        "move a folder around it. Work on your own layers.",
    ],
)
