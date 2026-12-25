# Material Workshop and MCP

Material Workshop runs inside the Open Painter add-on for Blender 5.2 or later.
You can use it offline. To let an AI assistant work in your scene, connect the
add-on to the [Open Painter relay](https://mcp.openpainter.dev/). A paired assistant
can texture a whole model: set up texture sets, name parts, bake, build and paint
the layer stack, look at renders of its work and export the maps.

## Work locally

In the Open Painter editor, press **N** to show the sidebar. Open **Assistant ›
Material Workshop**. Select a finish and try **Preview**.

| Finish | What to try |
| --- | --- |
| Shipyard steel | Turn up Raised chips, then compare light and heavy Rain wash. |
| Verdigris | Raise the age and inspect copper salts and mineral deposits. |
| Indigo kintsugi | Change the seed to find a different fracture pattern. |
| Limed oak | Choose a translucent Brush accent and follow the wood grain. |
| Safety enamel | Add a falling stripe across the existing rising stripe. |
| Hammered brass | Place a dark, rough accent in the recesses between polished highlights. |

See the [six new 0.19 finishes](workshop.md) for lacquer, leather, brass, copper,
walnut and celadon. The **Relief depth** slider sets how strongly height affects
the exported normal and ambient occlusion maps. The raw height map stays editable.

**Save Maps** writes a new folder under `~/OpenPainter/Textures`. **Open Output**
reveals the last completed folder. **Add as Layer Folder** also appends the
editable stack to your active texture set. Hide the folder to compare against the
previous stack or use Blender's Undo. Choose **Use baked edges and dirt** if you
have baked AO and curvature and want wear to follow the model.

## Pair an assistant

The official hosted relay requires [Materials+, Teams Growth or Teams Pro](https://openpainter.dev/pricing).
Bring your own AI client. Discovering the tools is public. Using them with your
Blender session requires approval from a paid account.

1. In Blender, enable **Preferences › System › Allow Online Access** if it is disabled.
2. Open **Assistant › Connect an AI Assistant** and choose what the assistant may do before
   you connect. Every option is off by default, and off again for the next session.

   | Option | Lets the assistant |
   | --- | --- |
   | (none) | Create swatch files and previews on your computer. |
   | **Edit** the selected set | Change the layers, masks and decals of the selected texture set. |
   | **Set up this scene** | Also create texture sets on your meshes, name their parts, bake maps and add geometry effects. |
   | **See its renders** | See the pictures it renders. When off, they stay on your computer. |

3. Choose **Start a Session**. Under **Connect your assistant**, pick your client and
   choose **Copy Setup**. The panel says where the copied text goes.

   | Client | What Copy Setup gives you |
   | --- | --- |
   | Claude Code | Two lines to run in a terminal: one removes the entry of an earlier session, and `claude mcp add --scope user` adds this one for every folder. |
   | Claude (desktop and web) | The name, address and key for **Customize › Connectors › Add custom connector**. Choose **API key** as sign-in, sent as `Authorization: Bearer`. |
   | Cursor | A server entry for `~/.cursor/mcp.json`. |
   | VS Code | A server entry for `.mcp.json` in the workspace. An older VS Code reads `.vscode/mcp.json`, with `servers` in place of `mcpServers`. |
   | Codex | A line that sets the key as an environment variable (in PowerShell's form on Windows) and a `codex mcp add` command that reads it. Start Codex from the same terminal. |
   | Gemini CLI | A server entry for `~/.gemini/settings.json`. |
   | Zed | A `context_servers` entry for Zed's settings. |
   | Another client | A JSON server entry with the address and an HTTP header. |

   The setup contains this session's key. Treat it like a password. Keep it out of
   prompts, shared projects, screenshots and source control. **Copy Key** and
   **Copy JSON** give the key alone and the plain server entry.
4. For a client that is not listed, add a Streamable HTTP server using this URL and set
   the copied key in the client's private bearer token field.

```text
https://mcp.openpainter.dev/mcp
```

If the client accepts a custom header, use `Authorization` with the value
`Bearer YOUR_SESSION_TOKEN`. Clients without support for bearer tokens or
custom HTTP headers cannot pair directly. The endpoint alone allows discovery.

5. Keep Blender open. Ask your assistant to run `connection_status` and show
   you the setup link. Open it on **openpainter.dev**. Check that the code matches
   the session you initiated and choose **Approve session**. The website never needs
   the Blender token. Each account can approve one session at a time.
6. Ask for `connection_status` again to see the permissions and any job in progress.
   You can revoke relay access in [Account › MCP](https://openpainter.dev/account/mcp).
7. Choose **End Session** when finished. Pairing also ends when you load a file or
   close the add-on, after two hours without a request and after eight hours in all.
   Each new connection uses a new token. A session accepts up to 96 renders, exports
   and swatches, and 2000 requests.

## Texture a model

> Texture the kiosk in this scene: teal enamel over steel with cream walls, hazard
> posts and worn edges. List its parts first and name them by what they are made of.
> Work at 1K, show me the front and the back, then export at 4K.

Turn on **Set up this scene** and **See its renders**. A mesh without a UV map can get an
automatic one. An assistant reads its playbook with `describe_fields` topic `workflow` and
usually works in this order.

| Step | Tools |
| --- | --- |
| Look at the scene | `inspect_scene`, `list_parts`, `render_view` |
| Set up | `create_texture_set`, `tag_parts`, `bake_maps` |
| Learn the fields | `describe_fields`, `search_library` |
| Build | `edit_stack`, `author_material`, `age_material`, `run_action` |
| Paint | `paint_strokes`, `paint_paths`, `edit_path` |
| Finish | `weather_relief`, `aging_timeline` |
| Check | `render_view`, `get_material`, `measure_material`, `undo_change` |
| Deliver | `configure_texture_set`, `export_textures` |

- **Parts.** `list_parts` numbers every connected shell of a mesh and reports where it
  sits and how big it is. `tag_parts` names groups of them. Each tag becomes a face
  attribute `op_tag_<name>` that a mask can read, so one texture set can hold paint,
  rubber, steel and glass without changing its geometry or UVs. With 0.20 a rule's
  `object` can be a pattern such as `*_Latch*`, and `parts` takes numbers and ranges.
  A glTF or FBX file often cuts a mesh open along every seam and hard edge. Parts are
  counted across those cuts, as they were modelled.
- **UV islands.** When one part holds several materials, `list_parts` with `islands: true`
  lists the pieces its UV layout is cut into. Artists usually cut it where a panel, a board
  or a sole ends, so a rule with `islands` gives a tag a clean edge where a box or a facing
  angle would leave a ragged one.
- **Copies that share a texture.** Screws, bolts or cartridges often lie exactly on one
  another in UV space, so one texture serves them all. `create_texture_set` reports that as
  `uv_shared`. A decal or stroke on one copy shows on every copy.
- **Real size.** `configure_texture_set` with `metres_per_unit` and `size_source` says how
  large the model really is and how the assistant knows. `author_material` needs it to build
  a material at real sizes, such as the growth rings of a wood, and sizes in answers are then
  in millimetres.
- **Grain direction.** `add_asset` takes `turn` in degrees, counter-clockwise, on every UV
  island alike. Where the islands lie at different angles, `author_material` `create_surface`
  follows the real part: `axis_v` runs along the grain in world directions. Without it, wood
  runs along the long side of every separate part, and every board is cut from its own place
  in the log.
- **Patterns.** A mask with `source: PROCEDURAL` and a named pattern draws grain, scratches or
  stains. With `projection: TRIPLANAR`, `units: PHYSICAL` and `feature_size` one cell of it is
  that many scene units wide on the model. `edit_stack` answers under `patterns` with the size
  each one came out at, and says when it is finer than the set's texels can draw. `source:
  NOISE` is only soft noise in UV space. A field that a mask's source does not read is
  refused, with the source to use instead.
- **Pattern levels.** The patterns do not fill the range from 0 to 1 alike, so a mask's
  `black` and `white` mean something else on each. `describe_fields` topic `catalogs` lists
  after every pattern the levels that half, a quarter and a tenth of it lie above. Fine
  grunge reads `[0.50 0.57 0.63]`: `black: 0.57` with `white: 0.6` shows a quarter of it,
  with crisp edges. `v` or `u` after the numbers says which way the pattern's lines run.
  `search_library` finds patterns by name too.
- **A model's own maps.** With 0.20, `create_texture_set` lists the images the model's own
  material shows as `model_maps`. A `NORMAL` there holds relief that is not in the mesh:
  `{op: add_model_maps, id: new:own}` keeps it under every material, and a wear or dirt mask
  follows it with `detail_normal_anchor: new:own`. With `maps: [BASE_COLOR, ROUGHNESS,
  METALLIC, NORMAL]` the artist's whole look becomes the bottom layer to go on from; packed
  roughness and metallic maps are taken apart. An image behind nodes that change it is named
  and left out, and packing or unwrapping the set makes the maps useless.
- **Edges and scratches.** With 0.20 the generator `WORN_EDGES` wears an edge in torn flakes
  that leave stretches of it alone. `amount` is how much of the edges is worn, `contrast` 6
  to 8 chips a coat and 2 to 2.5 rubs it thin, and `feature_size` with `units: PHYSICAL` is
  the size of a flake. Two masks with one seed, size and contrast draw the same flakes, so
  primer with an `amount` 0.05 to 0.1 above that of the bare metal over it shows as a ring.
  Bake `AO` too: it keeps the wear out of inner corners.
  `EDGE_WEAR` is an even line, for trim. Handling marks are the patterns `FINE_SCRATCHES` and
  `DRAG_SCRATCHES`; most of them belong in roughness. The playbook (`describe_fields` topic
  `workflow`, step 6) gives an assistant the rest.
- **Smart materials.** With 0.20, `search_library` lists the 50 library materials with
  their master controls, and `edit_stack` `add_asset` builds one inside a folder exactly as
  the Layers panel does: `{op: add_asset, id: new:paint, asset: "material:Worn Painted
  Metal", parent: new:body, controls: {"Paint Color": "#1f1f21", "Chip Amount": 0.16}}`.
  Tune it later with `{op: set, layer: new:paint, controls: {...}}`. Patterns and relief are
  fitted to the model's real size; `scale` makes them finer or coarser.
- **Effects.** An effect such as Dust, Dirt or Edge Wear is one layer, and `search_library`
  lists the `amount` its mask starts with. That amount is how much of the effect shows: the
  assistant looks at it after adding it (`render_view` with `mask_layer` and `on_model`
  draws the mask on the model) and turns it with `{op: set, layer, mask, values: {amount}}`.
  Dirt that still lies thinly over open faces is confined with the mask's levels:
  `values: {black: 0.3}` keeps only its strongest places. An effect drawn by patterns, such
  as Rust or Oil, lists no amount. Raising `black` and `white` of its masks together by 0.03
  to 0.05 leaves less of it, lowering them more. The layer's opacity thins all of it, which
  suits a film but not rust.
- **Automatic UVs.** `create_texture_set` with `unwrap: true` unwraps meshes that have no
  UV map, along their marked seams or by face angle, and packs them into one layout. A
  mesh that its seams leave stretched is cut by face angle instead. The layout follows the
  size the scene shows each object at, so a part scaled as an object gets its share. It
  reports texel density, how much of the texture is used and UV problems. Hand-made UVs
  still pack better for a shipped asset. When the model is only a few hundred texels
  across, the report says what to do: judge a small dense prop in renders no closer than
  one texel a pixel, and block a larger model in before raising the resolution.
- **Meshes laid out one by one.** Kit pieces and marketplace props often give every mesh
  the whole UV square, so in one texture set they overlap. `create_texture_set` says so in
  one line, and `configure_texture_set` with `pack: true` lays the meshes' islands out
  together at one texel density. It does that in a new UV map named Open Painter, which the
  meshes then render with; their own UV maps stay in the file. Pack before the first bake
  and the first layer.
- **Stretched UVs.** A box scaled from a cube keeps the cube's layout: every face a
  square, so its thin edges take most of the texture and detail smears along them.
  `create_texture_set` names the meshes whose faces get more than 2.5 times the texture
  one way than the other, on a tenth of their surface or a third of their texture.
  `configure_texture_set` with `unwrap: true` cuts and flattens those meshes again, keeps
  the islands of the others and lays all of them out together, in the same new UV map.
- **Meshes with several materials.** A texture set can texture some of a mesh's material
  slots, such as the body of a prop whose glass keeps its own material. `list_parts` and
  `tag_parts` then count only the faces in those slots: a shell that lies wholly in
  another slot is no part of the set, and one that lies partly in it is measured by its
  own faces. `pack` and `unwrap` refuse such a mesh, because a new layout would move the
  UVs of its other materials too.
- **Checks.** `measure_material` returns `checks`: base color that is too dark or too
  bright, dim bare metal, metallic that is neither metal nor not (0.3 to 0.7 on a quarter
  of the surface) and flat roughness. Each names the share of the surface it covers and
  the masked top-level layers it lies under, such as `It lies under Steel mechanism (79%)`,
  so the assistant knows which folder to open. Metal under a thin film of grime or dust
  reads 0.7 to 0.9 and is no finding: tarnish over a whole part has a metallic of 0.8,
  and a stain leaves that channel off. Dim bare metal is darkened with an oxide layer
  instead, which is how gun bluing and black oxide are built.
- **Layers.** `edit_stack` reaches every layer type, channel, mask, filter, text and
  decal. Decal artwork is drawn from text, rectangles, ellipses and polygons, for the
  texels of the model under it. It is drawn again when the set's resolution changes or an
  export is larger, unless you painted on its image. `opacity` makes a decal solid on clear
  glass, and `glow` makes it emit light, as on a screen. When a decal's smallest lettering is under
  about 8 texels tall at the set's resolution, `edit_stack` answers with a note that names
  the resolution at which it would read: a picture from a distance only shows it soft.
  An assistant's decal keeps its place in the scene, not on the object: move the model and
  the label stays behind. Put the model where it belongs first, or export before you move it.
  The operations of one call apply together or not at all.
- **Lights.** A decal's `glow` and any layer's emission channel reach the engine: with
  0.20 the Unreal and Unity Standard presets of `export_textures` write an emission map
  for a set that emits. The other engine presets always wrote one.
- **Paint.** `paint_strokes` follows the surface and stores editable vector strokes. It
  names every stroke that misses the surface and then paints none of them. With 0.20 it
  answers with the tagged parts the strokes landed on, and says when they lie where their
  layer does not show, such as on the back of a sheet.
- **Pictures.** `render_view` renders the model from any side. Its `map` option shows one
  finished channel flat in UV space, `baked` one baked map, `mask_layer` where one
  layer applies and, with 0.20, `tag` the faces a tag names. A flat picture comes with
  statistics. Add `on_model: true` to see the same map on the model from any camera,
  unlit: it shows where on the model a tag, a mask or a bake lands, which the flat picture
  cannot. Only the edited set's meshes are drawn, and nothing in your scene changes. The
  map reaches into the gaps between UV islands for the picture, so a UV seam shows no
  line that the textured model does not have. Faces of those meshes in material slots the
  set does not texture are drawn as dark glass, so a glass tube or a window does not hide
  the set's own parts behind it.
- **Deep stacks and 4K.** `configure_texture_set` picks the evaluator. `LIVE` draws the
  stack on the GPU and suits most work. It keeps layer results on the GPU, up to a quarter
  of the computer's memory. `CPU` is slower and needs less: use it for deep stacks at 2048
  on a computer short of memory, and for 4096 px and up. Resizing a stack of more than
  eight layers to 4096 picks `CPU` unless the call names an evaluator. A picture needs
  memory of its own while it renders, whatever the stack: about 2 GB more with a 1024 px set
  and 3 GB more with a 2048 px set, measured with EEVEE on an Apple silicon Mac. Work at 1024
  or 2048 and let `export_textures` evaluate at 4096.
- **Bake size.** Bake at the size you will export, then lower the working size again. Thin
  parts cover only a few texels and pick up their neighbours in a coarser bake.
- **Models made of many meshes.** With 0.20 every part of a set keeps its own texels in a
  bake. Before, each part extended its margin over the islands packed beside it, which
  left dark or blotchy occlusion and curvature on small parts of a tight atlas. The margin
  is now added once, for the whole set.
- **Bake device.** On Auto, a part too small to gain from the GPU bakes on the CPU, where
  starting the GPU would take longer than the bake. `settings: {device: "CPU"}` keeps a
  whole bake on the CPU, which needs about 2 GB less memory on an Apple silicon Mac.
- **Bake lengths.** The curvature edge width, bevel radius, ray distance and cage distance
  are lengths in scene units. With 0.20 they follow the model's size in a set an assistant
  creates or bakes, unless the call sets them in `settings`: the edge is about 1.25% of the
  model's size, and `bake_maps` answers with it as `edge_width`. Every edge-wear and chip
  mask reads that edge. Wear that covers whole faces means the edge is too wide, and wear
  that is hairline and broken means it is too narrow: bake again with
  `settings: {mean_curvature_distance: ...}`.
- **Long work.** Bakes, exports and renders run as jobs while Blender stays responsive.
  The assistant follows them with `job_status`. A request that answers at once has no
  job, and `job_status` then says so instead of repeating an earlier job's result.
- **Safety.** An assistant can edit the set you selected and the sets it creates. It cannot
  change your own painted or locked layers, or anything in a folder you locked. With 0.20 it
  cannot hide, fade, mask, filter or move a folder around them either, or give a part tag that
  masks them to other faces. Strokes and paths an assistant painted stay open to it in later
  sessions with 0.20, until you change one of them or paint on the same layer or mask
  yourself. Every change is one Blender undo step, and `undo_change` reverts the session's
  last change to the layers. A bake runs like one of your own: **Stop After This Map** ends it.

## Workshop recipes with 0.19

Check `connection_status` for the local version and find a key in the
`presets` object from `list_materials`. Use a compact recipe with
`preview_texture`, `simulate_aging` or `create_texture` on 0.19 or later.

```json
{"recipe":{"preset":"pebble_hide","resolution":1024,"height_distance":0.006}}
```

The add-on expands this locally. Explicit fields override the preset. If you send
`layers`, that array replaces all its accents. To edit just one accent, copy the
array from `list_materials` and edit its matching entry. Older add-ons need
the full recipe returned by that version. A saved `recipe.json` always contains
all the fields so the artist can reproduce the result after a catalog update.

## Art direction with 0.18 and later

Call `connection_status` first. A paired 0.18 add-on reports its version and supported
tools. Older versions can still use the original tools. Install the current add-on
to use the following workflow.

> Put two rows of raised brass studs on this strap. Use a path so I can move them.
> Add deposits around each base, check if the finish changes the height and
> show a close-up.

On an assigned plane centered at the origin in XY, call `paint_paths` with the
following arguments. On another mesh, change the world coordinates to fit it.

```json
{
  "id": "new:studs",
  "name": "Brass studs",
  "paths": [{
    "points": [[-0.8, 0, 0], [0, 0.2, 0], [0.8, 0, 0]],
    "radius": 0.025, "pattern": "DOTS", "pitch": 5, "separation": 6,
    "color": "#D6A85C", "roughness": 0.31, "metallic": 0.95, "height": 0.76
  }]
}
```

1. Pass one returned `stroke_ids` entry to `edit_path` as `stroke`. Supply only
   changed fields in `changes`, for example `{"pitch": 6, "offset": 1}`. An assistant
   must have drawn the path, in this session or an earlier one (this session only before
   0.20). Editing one by hand protects it from further changes.
2. Call `weather_relief` with `{"layer":"new:studs","finish":"BRASS","radius":3}`.
   It returns IDs for the folder and each layer. The finish follows the published
   output up through the source. See [placement and finishes](surface-paths.md).
3. With **See its renders** ticked, call `measure_material` with that folder's ID as
   `layer` and `["AO", "BASE_COLOR", "HEIGHT", "NORMAL"]` as `channels`. This compares
   two local snapshots, one with the folder hidden. The active stack stays unchanged.
   The report includes sampled texel counts, mask coverage, normal tilt, color
   luminance and per-channel differences. Each occupied UV texel counts once.
   Optional `bounds` restricts the comparison to a UV rectangle. The sample grid is
   256 px by default. Set `size` to `"512"` for finer details. Confirm small features
   with a close render at the intended resolution.
4. After `age_material`, call `aging_timeline` with dates up to the current age,
   such as `{"years":[0,3,7]}`. Use an outcome from `directed` for a custom mask.
   For instance, add a mask with `{"source":"GENERATOR","generator":"AGE",
   "age_signal":"soil","operation":"MULTIPLY"}` on the deposits layer. This
   follows the simulation through climate changes and maintenance events.

`paint_paths` writes only supplied material channels and defaults to base color
if none are provided. `paint_strokes` retains its existing color defaults.
Both accept `ao`, `emission`, `normal` (encoded tangent RGB) and `opacity_value`.
Brush `opacity` adjusts coverage independently.

## Direct a swatch material

> List the Open Painter presets. Preview the indigo kintsugi recipe with thinner
> gold seams. I will review it in Blender. Keep the seed, then save it at 1K and
> append an editable folder to the paired texture set.

| Tool | Result |
| --- | --- |
| `connection_status` | Reports whether Blender is listening, what you allowed and any running job. |
| `list_materials` | Returns the local substrate list and complete starter recipes (12 in 0.19). |
| `simulate_aging` | Calculates the finish's condition and wear in Blender. |
| `preview_texture` | Shows a lit 256 px tile in the Workshop. |
| `create_texture` | Saves maps, recipe, preview and smart material locally. Set `apply_to_set` to true to append a folder when authorized. |

To reproduce an output, put the saved `recipe.json` inside the tool's `recipe`
argument. This example runs with the default file-only permission.

```json
{
  "recipe": {
    "material": "CARBON_STEEL",
    "paint": "OIL_PAINT",
    "primer": "EPOXY_PRIMER",
    "color": "#115E62",
    "pattern": "panels",
    "environment": "COASTAL",
    "usage": "HEAVY",
    "maintenance": "NONE",
    "years": 7,
    "seed": 448,
    "wear": 0.45,
    "peeling": 0.72,
    "runoff": 0.6,
    "resolution": 1024,
    "layers": [
      {
        "name": "Cavity tint",
        "color": "#552912",
        "blend": "MULTIPLY",
        "opacity": 0.45,
        "mask": "cavities",
        "height_gate": "below",
        "level": 0.56,
        "feather": 0.08
      }
    ]
  },
  "apply_to_set": false
}
```

- Choose `continuous`, `panels`, `boards`, `brick` or `hex` at 256, 512 or 1024 px.
  The simulation accepts up to 120 years and 12 dated maintenance events.
  It models appearance for artists.
- Specify up to 12 extra fills, bottom to top. Omit channels you want to leave
  untouched. Decorative masks include veins, cracks, streaks, flecks, hammered
  dimples, stripes, halftone, rings and brush marks. The schema lists exact IDs.
  Adjust `repeats`, `direction` and `threshold` to change the marks.
- Anchor a layer to the height below it with `height_gate`. Choose `above` for
  peaks or `below` for cavities. Use `level` and `feather` to position and soften
  the transition. Editing that height moves the [anchor mask](anchor-points.md).
- The sample tiles show the material before geometry masks. Set `mesh_wear` to
  add **Exposed edges** and **Sheltered dirt** to the editable stack. Bake AO
  and curvature on the destination before applying it. To use a saved stack on
  another object, import `surface.openpaintmaterial` through **Assets › Library**.
- Use sRGB for base color and non-color data for the other texture inputs.
  ORM packs AO, roughness and metallic in R, G and B. Choose `OpenGL` (+Y) or
  `DirectX` (−Y) for `normal`. The normal already includes height. Use the
  16-bit height PNG separately for displacement.
- **Height Occlusion** on Blender export adds local shading to authored AO.
  To regenerate it after editing relief, disable the imported **Height occlusion**
  layer first so that you count the effect once.

## What leaves the computer

Blender initiates an outbound HTTPS connection. The relay handles tool names,
arguments and results in memory. A separate session identifier links to your account
for up to eight hours. The account service checks it before every tool call.
The results depend on your permissions.

- **Always:** recipes, the built-in catalog, numerical aging results and output names
  relative to your Open Painter folder.
- **With set edits or scene setup:** names, sizes and positions of objects and parts, material slot
  and texture set names, and the layer stack of the edited set.
- **With See its renders:** the JPEG renders the assistant asks for.

Mesh data, texture files, project files and absolute paths stay on your computer.
Only pair clients you trust. A holder of the session token can perform the enabled
actions until the session ends. The add-on accepts no remote scripts or file paths.

If Blender is busy, wait for it to finish. If a reply times out, check **Open
Output** and the layer stack before retrying. The relay keeps no durable job queue.
