# Material Workshop studies

Open the **Assistant** tab in the Open Painter sidebar (**N**). In **Material Workshop**,
choose a finish, select **1024** and click **Save Maps**. Use **Open Output** to find
the PNGs, an editable material and the expanded recipe. This works offline. For the
[hosted MCP](mcp.md), connect an assistant with a Materials+ or paid Teams account.

## Six finishes to take apart

[Download the study pack](https://github.com/caspianmoon/open_painter/releases/download/v0.19.0/Open-Painter-Materials-0.19.0.zip).
Unzip it and import a `.openpaintmaterial` through **Assets › Library**. Or try the
same finish on a new texture set with **Add as Layer Folder**. If a stack already
exists, the set keeps its existing physical surface settings.

| Finish | Local recipe key | First edit |
| --- | --- | --- |
| Black lacquer on brass | `black_lacquer` | Fade **Exposed brass** and leave **Polished shoulders** visible to keep the gloss of a worn corner. |
| Pebbled hide | `pebble_hide` | Lower the roughness of **Waxed grain**. Its height selection leaves the folds matte. |
| Turned brass | `turned_brass` | Reduce **Dull tarnish** and inspect the fine horizontal cuts in **Machine feed**. |
| Sea copper | `sea_copper` | Hide **Salt crust** and **Green carbonate** in turn to uncover the oxide underneath. |
| Oiled walnut | `oiled_walnut` | Change **Oil finish** roughness, then soften the grain by lowering **Open vessels**. |
| Celadon glaze | `celadon` | Lighten **Crazing** and tint **Copper glaze** independently of the iron specks. |

## Scale, wear and light

- **Relief depth** is the distance in metres between black and white height on
  a one-metre tile. Lower it if a surface sparkles or looks embossed. Zero
  flattens its generated normals. Height values are preserved.
- **Tool marks** run along the selected direction. **Pores** adds tiny clustered
  pits, **Mineral bloom** breaks up the borders of deposits and **Crazing** adds
  primary cracks with finer branches. Use **Rim wear** on a wrapped strip.
  Horizontal follows the top and bottom of the tile. Repeating across that axis
  repeats the worn band. For wear that follows a model, bake AO and curvature and
  select **Use baked edges and dirt**.
- Change the seed for another cut of wood or a different damage pattern. Keep it
  fixed when comparing layer settings. **Preview** is a quick 256 px check.
  Inspect the 1K export before judging hairlines and small pits.

## About the renders

Open **Field Camera.blend** in Blender 5.2 or later to inspect the lacquer,
leather and brass shaders. The geometry, knurling, lettering, optics and lights
are Blender scene elements. The six Workshop finishes supply the material maps.
The renders use Cycles and Blender's built-in studio environment. The portable
scene uses the same lights with a plain world, so reflections will differ slightly.
The website's channel views isolate the three camera finishes and retain shaded
hardware. Height is displayed with extra contrast (0.40 to 0.69) and the AO view
includes Cycles contact occlusion. The source maps are unchanged.

To reproduce the studies from source, run these commands from the repository root
with Blender installed. The isolated runner opens one background process per command.
Outputs are under `.blender-test/studies`. The generator also re-imports each native
stack and compares its channels to its source.

```sh
python3 scripts/run_selected_tests.py "$PWD/scripts/workshop_studies.py"
for view in hero mobile maps hide lacquer brass wood copper glaze copper-1 copper-2 copper-3 copper-4 project
do
  OP_SHOTS="$view" python3 scripts/run_selected_tests.py "$PWD/scripts/render_workshop_studies.py"
done
```
