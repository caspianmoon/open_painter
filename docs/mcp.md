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
2. Open **Assistant › Material Workshop** and choose what the assistant may do before
   you connect. Every option is off by default, and off again for the next session.

   | Option | Lets the assistant |
   | --- | --- |
   | (none) | Create swatch files and previews on your computer. |
   | **Allow edits to this set** | Change the layers, masks and decals of the selected texture set. |
   | **Allow scene setup** | Also create texture sets on your meshes, name their parts, bake maps and add geometry effects. |
   | **Share previews** | See the pictures it renders. When off, they stay on your computer. |

3. Choose **Connect MCP**. Once connected, use **Copy Token** for a client with
   bearer authentication, or **Copy Config** for one that accepts a JSON server
   entry with HTTP headers. Treat this credential like a password. Keep it out of
   prompts, shared projects, screenshots and source control.
4. Add a Streamable HTTP server using this URL and set the copied token in the
   client's private bearer token field.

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
7. Choose **Disconnect** when finished. Pairing also ends when you load a file or
   close the add-on, after two hours without a request and after eight hours in all.
   Each new connection uses a new token. A session accepts up to 96 renders, exports
   and swatches, and 2000 requests.

## Texture a model

> Texture the kiosk in this scene: teal enamel over steel with cream walls, hazard
> posts and worn edges. List its parts first and name them by what they are made of.
> Work at 1K, show me the front and the back, then export at 4K.

The model needs a UV map. Turn on **Allow scene setup** and **Share previews**.
An assistant usually works in this order.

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
  rubber, steel and glass without changing its geometry or UVs.
- **Layers.** `edit_stack` reaches every layer type, channel, mask, filter, text and
  decal. Decal artwork is drawn from text, rectangles, ellipses and polygons, at the
  density of the model's texels at 4K. `opacity` makes a decal solid on clear glass, and
  `glow` makes it emit light, as on a screen.
  The operations of one call apply together or not at all.
- **Paint.** `paint_strokes` follows the surface and stores editable vector strokes. It
  names every stroke that misses the surface and then paints none of them.
- **Pictures.** `render_view` renders the model from any side. Its `map` option shows one
  finished channel flat in UV space, `baked` one baked map and `mask_layer` where one
  layer applies.
- **Deep stacks and 4K.** `configure_texture_set` picks the evaluator. `LIVE` draws the
  stack on the GPU and suits most work. `CPU` is slower and needs far less memory. Use it
  for stacks of about a hundred layers and for 4096 px and up.
- **Bake size.** Bake at the size you will export, then lower the working size again. Thin
  parts cover only a few texels and pick up their neighbours in a coarser bake.
- **Long work.** Bakes, exports and renders run as jobs while Blender stays responsive.
  The assistant follows them with `job_status`.
- **Safety.** An assistant can edit the set you selected and the sets it creates. It cannot
  change your own painted or locked layers. Every change is one Blender undo step, and
  `undo_change` reverts the session's last one.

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
   changed fields in `changes`, for example `{"pitch": 6, "offset": 1}`. A path
   must belong to this session. Editing one by hand protects it from further changes.
2. Call `weather_relief` with `{"layer":"new:studs","finish":"BRASS","radius":3}`.
   It returns IDs for the folder and each layer. The finish follows the published
   output up through the source. See [placement and finishes](surface-paths.md).
3. With **Share previews** enabled, call `measure_material` with that folder's ID as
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
- **With Share previews:** the JPEG renders the assistant asks for.

Mesh data, texture files, project files and absolute paths stay on your computer.
Only pair clients you trust. A holder of the session token can perform the enabled
actions until the session ends. The add-on accepts no remote scripts or file paths.

If Blender is busy, wait for it to finish. If a reply times out, check **Open
Output** and the layer stack before retrying. The relay keeps no durable job queue.
