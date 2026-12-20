# Surface paths and relief finishes

An Open Painter path is a vector stroke with editable control points. Its brush writes
the material channels you choose. A second stack can follow the height and normal
detail of that stroke, even after you change the curve.

| Brass paths on teal enamel | With exposed rims, deposits and contact shadows |
| --- | --- |
| ![Base compass rendered in Blender](compass-base.jpg) | ![Weathered compass rendered in Blender](compass-weathered.jpg) |

These are two Cycles renders of the same 512 px texture set. The compass uses 14,763
brush samples. A 256 px comparison found no change to the height channel when the
brass finish was added.

## Draw or reshape a path

1. Select a paint layer on an assigned mesh. In the 3D Viewport open **Paint Material**
   and select the brush values and channels. Try **Height** at 0.7 for a raised seam
   or 0.35 for a cut. The neutral height is 0.5.
2. Click **Draw Surface Path**. Click the surface to add points. Drag a handle to
   reposition it. The guide shows the control polygon. Press **Enter** to project and
   paint, or **Esc** to discard. You can also draw into a Vector Strokes mask.
3. In **Stamps and Stroke Details → Vector Strokes**, select the stroke.
   **Move Points in View** reopens the handles. **Edit Surface Path** gives numerical
   control, including point positions, widths and the 3D cursor. **Fit Surface Path**
   converts an ordinary stroke. Duplicate the stroke first to keep a freehand original.

| While drawing | Result |
| --- | --- |
| Shift-click | Insert near the closest segment |
| X over a point | Remove it |
| Backspace | Remove the last point |
| C | Close or open the loop |
| S | Alternate between straight segments and a smooth curve |
| D | Cycle through line, stitches and dots |
| Middle mouse and wheel | Navigate the view |

### Placement

**Pitch** measures the distance between repeats in brush radii. A closed loop fits a
whole number of repeats and stamps the seam once. **Phase** moves the pattern along
the line. **Stitch Length** is a fraction of pitch between the centers of the two
end caps. At pitch 8 and length 0.5, four radii separate the end caps of a stitch.
The round tips extend a further radius on each end. For two parallel rows use
**Row Separation**. **Side Offset** moves both rows together. Start and end taper are
fractions of the open path length. Each control point can scale the width from 0 to 4.

Paths use the selected texture set. A screen brush resolves at the first click.
Projection looks for the nearest assigned surface. Add points around tight bends and
split a path at gaps, folds or close parallel sheets. The algorithm measures distance
on a sampled center line. Offset rows may compress around corners. It does not solve a
shortest path across mesh topology. A path holds at most 512 points and 20,000 dabs.
Use the freehand brush for multi-set painting, simulation brushes or smudging.

## Give relief its own finish

1. Select the visible layer with **Height** or **Normal** enabled, then choose
   **Weather Relief**. Pick steel, brass, copper, leather, ceramic or stone.
2. Set the reach in texture pixels. Blend broad shoulders and narrow edges with
   **Fine Detail**. **Breakup** reduces wear and deposits with a seeded pattern.
   Setting any one of the three layer opacities to zero omits that layer.
3. Edit the resulting passthrough folder as usual. **Exposed rims** affects color,
   roughness and metallic. **Recess deposits** fills concavities with a rougher,
   dielectric material. **Contact shadows** multiplies the AO channel. Hiding the
   folder lets you check the original material.

The folder reads a published output through the source layer, including its masks
and the layers below it in its group. To restrict the result, mask the folder or use
an isolated group. Each effect is also available as a standalone generator. Choose
a Micro Height or Micro Normal anchor under **Micro Details**. No mesh bake is required.

Relief occlusion samples local height in eight directions, with a correction for tilted
surfaces. Normal-only inputs use local slope divergence to estimate cavities. These
UV-space estimates can pick up nearby islands. Use a mesh AO bake for shadows from
surrounding geometry and check island margins. The finish preserves the original
height and normal maps.

## Link a custom layer to time

Apply **Material Aging** to the set. Add a **Generator** mask to a custom layer,
choose **Material Aging** and pick one of the 24 outcomes. Try *handling polish*
on exposed rims, *soil* on deposits or *corrosion* over a pitting mask. Use Multiply
to retain the spatial pattern. Black and white levels choose when the effect starts
and saturates. Invert fades it out as the material ages. The mask follows the
art-directed simulation on each aging update. Pausing live updates or removing the
aging folder leaves the last evaluated amount in place.
