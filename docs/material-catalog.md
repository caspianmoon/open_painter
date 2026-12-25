# Smart material catalog

Open Painter includes 50 authored smart material compositions with editable layers. Recipes are original data stored in `src/open_painter/smart_materials/catalog.py`. They compose texture fills, texture procedurals, and grayscale masks; they do not build shader effect graphs. The output material displays the resulting Base Color, Roughness, Metallic and Height textures.

Version 0.2.6 adds 13 generated wear/relief inputs and revises all 50 materials,
including image-based scratches, chipped coatings, welds, blisters and rubber
fissures. Height now contributes to exported normals. See the
current material review and validation.

Version 0.20.0 retuned the wear of all 50 materials and of the effects. Edges wear with the
Worn Edges generator, scratches are the Fine Scratches pattern, and marks gather in places
instead of covering a surface evenly. Sprayed coats lie on a primer that breaks off a little
inside the paint's chips. Oil, tarnish, soot and grime on metal are films the metal shows
through; they used to turn it pale grey at their edges. Old Brass, Worn Painted Metal, Factory Powder-Coated Metal, Military
Painted Steel and Old Enamel Metal are built from patterns alone, without a generated picture. A material already in a file keeps its look until its folder is updated.

The earlier version 0.2.5 added 15 generated scalar surface-detail sources across all 50
materials. They supply fine grain, pores, mineral structures and handling marks;
color, roughness, height and mesh-aware masks remain editable. Existing material
instances in saved projects are preserved; apply an updated library recipe to
use its new inputs. See generated material quality and validation.

A material is inserted as an isolated folder above the selected layer. Its children are stored from substrate to topmost effect, and the library selects the folder after insertion. Coating-loss masks belong to coating layers: hiding paint exposes the underlying metal or timber. A mask on the whole folder deliberately affects its substrate too.

Rusting Painted Steel, Abandoned Machinery, Painted Concrete and Post-Apocalyptic Scrap Metal combine worn edges with paint that comes off in places, as on scanned paint: sound paint between the places, crumbs at their rims and, on steel, rust bleeding out over the paint. Heavy Chipped Paint loses its paint the same way, down to a ring of primer. The stains and the crumbs are layers of their own above the paint, and the Flaking control moves them together (Paint Loss on Heavy Chipped Paint; Scrap Metal has none, since a material has at most eight controls). Mask operations remain visible and editable in the layer's mask stack.

Missing mesh maps are checked before adding anything. Baking them is an explicit operation. A failed composition restores the existing layers, selection, output dirty flags and display surface settings. Recipes do not substitute noise for missing geometry information.

## Material recipes

The map requirements below include every mesh-aware effect in the recipe. Materials marked “None” use surface texture patterns and can be applied before mesh-map baking. Each mask amount, procedural scale, channel value, channel enable switch and layer remains editable.

| Material | Layers | Required maps | Authored surface and effects |
| --- | ---: | --- | --- |
| Clean Brushed Steel | 2 | None | Fine parallel brushing with shallow hairlines that alter roughness rather than paint white marks. |
| Worn Brushed Steel | 5 | AO, Curvature | Brushed grain with isolated handling scratches, polished high points and fine cavity grime. |
| Machined Aluminum | 2 | None | Fine cutter striations and a restrained anisotropic aluminum response without embossed concentric rings. |
| Scratched Aluminum | 4 | Curvature | Machined aluminum with sparse tapered cuts and small localized dents. |
| Cast Iron | 4 | AO, Curvature | Dark porous oxide skin over cast iron, with fine casting pits and restrained exposed creases. |
| Raw Industrial Steel | 4 | AO | Dark rolled steel with a thin grain-correlated mill-scale skin, shallow rolling scratches and small oxidation sites. |
| Polished Chrome | 4 | None | Mirror chromium with faint roughness hairlines, wipe residue and recognizable fingerprint ridges. |
| Old Brass | 5 | AO, Curvature | Warm brass under a broken brown tarnish, dark in the recesses and rubbed bright where hands reach it. |
| Antique Bronze | 5 | AO, Curvature | Smooth aged bronze with shallow casting grain and granular green oxidation concentrated in recesses. |
| Oxidized Copper | 5 | AO, Position | Copper beneath fine brown oxidation and granular turquoise patina, with sheltered deposits and subtle rain washing. |
| Worn Painted Metal | 8 | AO, Curvature | Paint over primer and dull steel: torn chips along the edges with a ring of primer, scuffs, a few deep scratches. |
| Heavy Chipped Paint | 8 | AO | Thick old paint lost in large flakes, down to a thin primer and pitted, corroded steel. |
| Factory Powder-Coated Metal | 3 | Curvature | An even satin powder coat with shallow orange peel, small chips on exposed corners and light handling marks. |
| Military Painted Steel | 9 | AO, Curvature, World Normal | Matte olive paint over red-brown primer: chips down to rusting steel, scuffed faces and dusty recesses. |
| Old Enamel Metal | 6 | AO, Curvature | Glossy cream enamel, yellowed in places, with fine crazing and chips that rust at their edges. |
| Rusting Painted Steel | 8 | AO, Curvature, Position | Red paint with broken corrosion sites, dark rust below the paint and thin downward runoff. |
| Automotive Painted Metal | 5 | None | Primer and saturated paint under clearcoat, with fine roughness-only wash marks and shallow hairlines. |
| Burned Painted Metal | 7 | AO, World Normal | Raised heat blisters and ruptured craters share their relief, scorched rims and exposed dark interiors. |
| Heavy Rust | 5 | AO | Layered dark oxide and fine ragged corrosion scales, with small orange growth sites and recessed deposits. |
| Surface Rust | 3 | None | Brown and orange flash rust blooming in patches over largely intact brushed steel, speckled at the rims. |
| Wet Rust | 4 | AO | Dark wet corrosion with shallow granular relief, rough dry flakes and glossy moisture in recesses. |
| Galvanized Steel | 3 | None | Fine zinc spangles expressed mainly in reflectance and roughness, with light grain-sized oxidation. |
| Welded Steel | 4 | AO | A raised image-authored weld bead with overlapping solidification pools over brushed steel. |
| Heat-Treated Metal | 5 | None | Nested UV-positioned straw, brown, violet and blue temper bands over fine brushed steel. |
| Greasy Machinery | 6 | AO | Machined steel under a broad oil film wiped thin in streaks, with glossy grease in the recesses and dust stuck in it. |
| Abandoned Machinery | 9 | AO, Curvature, Position, World Normal | Sharp broken paint over granular corrosion, with localized oil leakage, protected grime and sparse surface dust. |
| Injection-Molded Plastic | 3 | None | Fine satin plastic texture with subtle molding-flow roughness and shallow grain. |
| Worn Hard Plastic | 5 | AO, Curvature | Hard polymer with small stress-whitened cuts, polished edges, fine handling ridges and recessed dirt. |
| Soft-Touch Plastic | 3 | None | Fine matte rubberized finish with shallow abrasion and restrained oily handling marks. |
| Sun-Damaged Plastic | 4 | World Normal | Exposure-driven bleaching of a dry polymer surface with fine open fissures and chalky micrograin. |
| Dirty Rubber | 5 | AO, Curvature | Dark rubber with shallow scoring, rubbed high points and fine granular earth embedded in recesses. |
| Cracked Old Rubber | 5 | AO | Dry faded rubber with open branching cracks, recessed dark fissures and dusty crevices. |
| Fresh Oak | 3 | None | Open oak vessels and gently bending growth fibers carry actual height and roughness detail. |
| Old Worn Wood | 5 | AO, Curvature | Open weathered vessels, uneven longitudinal relief, embedded grime and shallow abrasion. |
| Painted Wood | 5 | AO, Curvature | Blue paint has a raised broken film over recessed oak vessels; chips share their color and height boundary. |
| Weathered Outdoor Wood | 5 | AO, Position | Bleached open timber vessels and uneven eroded fibers give deep dry relief beneath moisture stains. |
| Burnt Wood | 4 | World Normal | Carbonized grain stands above open heat fissures, with sparse soft ash resting on exposed surfaces. |
| Oiled Dark Wood | 4 | None | Oiled timber retains open vessel relief while its smooth fiber crowns carry the polished highlights. |
| Rough Concrete | 3 | None | Rough cement has multiscale aggregate relief and recessed air pockets distributed without UV stretching. |
| Old Dirty Concrete | 5 | AO, Position | Worn granular cement and open spalls remain tactile beneath runoff, fine dirt and weathering. |
| Painted Concrete | 5 | AO, Curvature | A raised off-white paint film follows cement grain; irregular losses reveal rough lower substrate. |
| Polished Marble | 3 | None | Polished calcite veins stay nearly level, while shallow abrasion breaks the clear polished reflection. |
| Granite | 4 | None | Interlocking feldspar, dark mica and quartz share a mineral field with slight differential grain relief. |
| Weathered Stone | 6 | AO | Eroded stone has open mineral relief and pitted grains, with localized dark moisture and moss. |
| Worn Leather | 5 | AO, Curvature | Rounded hide grain and compressed irregular creases remain visible in the broken specular response. |
| Cracked Old Leather | 5 | AO, Curvature | Dry hide uses irregular generated creases and small grain lobes, with recessed fissures and rubbed crowns. |
| Denim Fabric | 5 | AO, Curvature | Diagonal twill yarns have rounded height profiles, indigo warp color and fine worn thread crowns. |
| Canvas Fabric | 5 | AO, Curvature | Plain woven canvas has individually raised yarns, narrow recessed crossings and restrained fiber wear. |
| Sci-Fi Panel Surface | 6 | AO, Curvature | Raised fine-grained panel coating exposes lower alloy at chips; service abrasion cuts into the coating. |
| Post-Apocalyptic Scrap Metal | 10 | AO, Curvature, Position, World Normal | Lower pitted steel, raised corrosion scales and two chipped coating levels share coherent color and relief. |

## Reusable effects

Sixteen effects insert one independently masked fill layer: Rust, Dirt, Dust, Edge Wear, Chipping, Scratches, Grease, Water Stains, Edge Polish, Oil, Fingerprints, Copper Patina, Soot, Wet Surface, Rust Streaks and Moss. When a folder is selected, the new effect is placed above its children. Otherwise it is placed above the selected layer in the same parent folder.

Scratches changes Roughness and Height. Edge Polish, Fingerprints and Wet Surface change Roughness. These channel-only effects preserve the color and metallic response below them. Rust, coatings and patina carry their own dielectric Metallic values rather than merely tinting bare metal. Dirt, Grease, Oil, Soot, Water Stains and Rust Streaks are films and leave Metallic to what they lie on. Oil only darkens what is lighter and smooths what is rougher than itself. Rust, Oil, Soot, Water Stains and Rust Streaks sit in places. Rust also follows worn edges when Curvature is baked, and Rust Streaks stay off faces that look up when World Normal is baked.

## Authoring conventions

Colors in the recipes are linear RGB. Raw-metal colors describe reflectance; paint, rust, dirt and wood colors describe diffuse albedo. Height is a signed modulation around neutral 0.5; negative amplitudes make scratch/pit signals depressions. Surface color and roughness use restrained correlated variation. Seeds are stable for a material, layer and chosen seed, including after saving and reopening.

Relief is shallow. The full height range is 2.5% of the model's size, so a coat stands 0.01 to
0.015 above what it covers: that reads as the edge of a chip, while 0.05 reads as embossing. A
primer takes the seed of the coat above it (`seed_step`), so both masks draw the same flakes.
Occlusion-driven dirt has a contrast near 1.2; at 3 it covers every face that is only a little
shaded.

Recipe `surface` parameters set scalar anisotropy or clearcoat response on the texture-set output material. They are explicit display parameters; an exported Base Color/Roughness/Metallic/Height map set does not itself encode anisotropy or a separate clearcoat lobe. Brushing and machining marks are still evaluated into textures.

Welded Steel and Heat-Treated Metal provide authored procedural placement of bead-like marks and temper-color regions. They do not infer actual weld paths or heat exposure from a model. Sci-Fi Panel Surface provides repair-coating variation and accepts additional painted or imported decal layers; it does not invent model-specific panel IDs. Weathered Stone's moss is a separate layer that can be hidden or deleted. These distinctions let artists choose placement deliberately.

## PBR references

The metal constants for aluminum, chrome, copper and zinc use approximate linear Rec.709 F0 values from [Adobe's metal material reference table](https://experienceleague.adobe.com/en/docs/substance-3d/general-knowledge/asm/metal-material-references). Steel, brass and bronze are authored alloy estimates rather than claims of measured samples.

The separation of conductive metal from dielectric corrosion, paint and dirt follows [Adobe's PBR Guide, Part 2](https://www.adobe.com/learn/substance-3d-designer/web/the-pbr-guide-part-2). Base Color contains material reflectance rather than baked scene lighting; roughness and mask images are linear data. Layer colors, damage amounts and scales are Open Painter authoring choices, not copied Substance assets.

Scalar surface controls follow [Blender's Principled BSDF documentation](https://docs.blender.org/manual/en/latest/render/shader_nodes/shader/principled.html). Clearcoat adds an additional specular response; it is distinct from lowering the base roughness.

## Validation

`tests/integration/catalog_materials.py` checks required-map preflight, rollback after a partial composition, all 50 editable hierarchies, independent pixel fingerprints, signed height values, effect channel isolation, folder effect order and save/reopen texture equality. Its synthetic mesh-map inputs test composition; geometric baker accuracy is tested separately. Static catalog auditing also checks unique recipe structures, finite values, supported procedural identifiers and unmasked substrates.

`scripts/render_catalog_previews.py` renders the composed output textures at 256 pixels on a beveled, UV-unwrapped sample with a real recessed cavity. Mesh maps are baked at 1024 pixels. This fixture makes both convex wear and concave grime/patina visible; thumbnail review supplements numerical validation. Pass `-- --material 'Material Name'` to render one entry. The library's own thumbnails are the grooved sphere at 512 pixels: `-- --shape curved --size 512 --samples 32 --output <new folder>`. Copy the PNG files from there into `assets/previews`.
