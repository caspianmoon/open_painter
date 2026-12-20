# Painter workflow comparison for Open Painter 0.18

This is a scoped comparison of artist tasks. It records the workflows exercised for
this release and the differences still worth testing. It does not establish general
feature parity or a visual quality ranking.

| Artist task | Open Painter 0.18 | Evidence and remaining gaps |
| --- | --- | --- |
| [Paint along a path](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/painting/path-tools/path) | Place and move control points in the viewport. Fit freehand marks, adjust widths, draw paired seams or stamp a loop at even intervals. | The viewport test places three points and tests both cancelling and accepting a drag. Curves use a control polygon with automatic tangents. Individual Bézier handles and interactive stamp previews during placement remain open. |
| [Reuse a stack result with anchors](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/effects/anchor-point) | Publish a channel, mask, group or the stack up through a layer. Relief finishes consume height and normal anchors. | A Blender test changes painted rivets to a stripe and checks wear, occlusion and undo. Height horizon sampling remains local to the UV image. |
| [Layer materials dynamically](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/features/dynamic-material-layering) | Blend channels, isolate a folder or let it see the backdrop. Add an aging outcome to another mask. Compare with a group hidden on a snapshot. | The assistant tests verify layer contribution and age changes. Exporting separate repeating material stacks and masks into a compatible runtime shader is a distinct workflow that this release does not implement. |
| [Wrap artwork with a projection grid](https://experienceleague.adobe.com/en/docs/substance-3d-painter/using/painting/fill-projections/warp-projection) | Place decals, project a fill or draw a curve on the surface. | The whole-model test exercises decal placement and opacity. A deformable control grid for fitting a logo to compound curvature remains open. |

## Reproducing the checks

Run the background Blender suites individually using the repository's memory guard.

```sh
python3 scripts/run_selected_tests.py mcp_paths.py relief_finish.py weathering_shader.py mcp_mesh_tools.py
python3 scripts/run_selected_tests.py --cap-gb 4 material_painting.py stroke_parity.py
```

The window test is in `tests/integration/vector_brush_ui.py`. See [testing](../TESTING.md)
for isolated Blender setup. The [surface path guide](surface-paths.md) shows the same
brass compass before and after the finish. Those pictures are an Open Painter example.
A paired benchmark would need the same inputs, lighting, artist time and export settings
in both applications.
