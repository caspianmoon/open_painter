# Material Workshop and MCP

Material Workshop runs inside the Open Painter add-on for Blender 5.2 or later.
You can use it offline. To let an AI assistant work with the same tools, connect
the add-on to the [Open Painter relay](https://mcp.openpainter.dev/).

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

**Save Maps** writes a new folder under `~/OpenPainter/Textures`. **Open Output**
reveals the last completed folder. **Add as Layer Folder** also appends the
editable stack to your active texture set. Hide the folder to compare against the
previous stack or use Blender's Undo. Choose **Use baked edges and dirt** if you
have baked AO and curvature and want wear to follow the model.

## Pair an assistant

1. In Blender, enable **Preferences › System › Allow Online Access** if it is disabled.
2. Open **Assistant › Material Workshop**. By default the assistant can create local
   files and previews only. To let it append layers, select the intended texture set
   and check **Allow edits to this set** before connecting.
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

5. Keep Blender open. Ask the assistant to call `connection_status`. Check
   `connected` and, for layer edits, `can_apply`.
6. Choose **Disconnect** when finished. Pairing ends on disconnect, file load,
   add-on shutdown or after two hours. Each new connection uses a new token.
   A session accepts up to 32 texture creations or 512 total requests.

## Direct a material

> List the Open Painter presets. Preview the indigo kintsugi recipe with thinner
> gold seams. I will review it in Blender. Keep the seed, then save it at 1K and
> append an editable folder to the paired texture set.

| Tool | Result |
| --- | --- |
| `connection_status` | Reports whether Blender is listening and whether layer edits are permitted. |
| `list_materials` | Returns the local substrate list and six complete starter recipes. |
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

Blender initiates an outbound HTTPS connection. The online relay passes recipes,
tool names, the built-in catalog and result metadata, including relative output
names and numerical aging results. The add-on keeps meshes, pixels, project files,
EXR masks and absolute paths local. The client receives no image or download URL.
Only pair clients you trust. A holder of the session token can perform the enabled
actions until the session ends. The add-on accepts no remote scripts or file paths.

If Blender is busy, wait for it to finish. If a reply times out, check **Open
Output** and the layer stack before retrying. The relay keeps no durable job queue.
