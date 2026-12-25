"""Physical scale awareness (0.9.5): sizes in metres resolve per asset and follow the mesh."""
import sys
from pathlib import Path
from time import monotonic
from unittest.mock import patch

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import open_painter
from open_painter.core import layer_stack as stack, material_manager
from open_painter.core import texture_set_manager as sets
from open_painter.evaluation import cache, dependencies, physical, shader_preview
from open_painter.utils.ids import new_id


def cube(name, size):
    bpy.ops.mesh.primitive_cube_add(size=size)
    obj = bpy.context.object
    obj.name = name
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(island_margin=.02)
    bpy.ops.object.mode_set(mode='OBJECT')
    return obj


def ready(scene, ts):
    deadline = monotonic() + 60
    while monotonic() < deadline:
        shader_preview.tick(scene, ts)
        info = shader_preview.diagnostics(scene, ts)
        assert not info['error'], info
        if shader_preview.current(scene, ts):
            return info
    raise AssertionError(shader_preview.diagnostics(scene, ts))


open_painter.register()
if bpy.app.timers.is_registered(cache.tick):
    bpy.app.timers.unregister(cache.tick)
scene = bpy.context.scene
bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
mug_object, truck_object = cube('Mug', 1.0), cube('Truck', 4.0)
truck_object.location.x = 6
mug, truck = sets.create(scene, 'Mug', 512), sets.create(scene, 'Truck', 512)
sets.assign(scene, mug, mug_object)
sets.assign(scene, truck, truck_object)
mug_density, truck_density = physical.density(mug), physical.density(truck)
assert mug_density and truck_density and abs(truck_density / mug_density - 4) < 1e-3, (mug_density, truck_density)
assert 'Texel' in physical.describe(mug) and 'tile' in physical.describe(mug)


def build(ts):
    layer = stack.add(ts, 'FILL', 'Scratches')
    prop = stack.channel_for(layer, 'BASE_COLOR')
    prop.procedural = 'FBM'
    prop.units, prop.feature_size = 'PHYSICAL', .1          # 10 cm cells
    blur = prop.effects.add()
    blur.kind, blur.units, blur.physical_radius = 'GAUSSIAN_BLUR', 'PHYSICAL', .02   # 2 cm blur
    warp = prop.effects.add()
    warp.kind, warp.units, warp.physical_radius, warp.feature_size = 'WARP', 'PHYSICAL', .01, .25
    mask = layer.masks.add()
    mask.id, mask.source, mask.generator = new_id(), 'GENERATOR', 'SCRATCHES'
    mask.units, mask.feature_size = 'PHYSICAL', .002        # 2 mm scratch cells
    return layer.id


mug_layer, truck_layer = build(mug), build(truck)


def values(ts, layer_id):
    layer = next(l for l in ts.layers if l.id == layer_id)
    prop = stack.channel_for(layer, 'BASE_COLOR')
    return dict(scale=prop.procedural_scale, blur=prop.effects[0].radius, warp=prop.effects[1].radius,
                warp_noise=prop.effects[1].scale, mask=layer.masks[0].noise_scale)


m, t = values(mug, mug_layer), values(truck, truck_layer)
print('PHYSICAL_SCALE_VALUES', {'mug': m, 'truck': t}, flush=True)
assert abs(m['scale'] - mug_density / .1) < 1e-3 and abs(t['scale'] - truck_density / .1) < 1e-3
assert abs(t['scale'] / m['scale'] - 4) < 1e-3, 'four times the tile size: four times the repeats'
assert abs(m['blur'] / t['blur'] - 4) < 1e-3, 'the same 2 cm covers four times fewer texels on the truck'
assert abs(m['blur'] - .02 / physical.texel_size(mug)) < 1e-3
assert abs(m['warp'] - .01 / physical.texel_size(mug)) < 1e-3 and abs(m['warp_noise'] - mug_density / .25) < 1e-3
assert abs(t['mask'] / m['mask'] - 4) < 1e-3 and abs(m['mask'] - mug_density / .002) < .01, 'generator noise follows too'
print('PHYSICAL_SCALE_RESOLVE_OK', flush=True)

# Triplanar cells are world-sized already: repeats per world unit, independent of density.
prop = stack.channel_for(next(l for l in mug.layers if l.id == mug_layer), 'BASE_COLOR')
prop.projection = 'TRIPLANAR'
assert abs(prop.procedural_scale - 1 / .1) < 1e-6
prop.feature_size = .0005
assert abs(prop.procedural_scale - 2000) < .1, 'half a millimetre of grain on a prop at real size'
prop.projection, prop.feature_size = 'UV', .1
assert abs(prop.procedural_scale - mug_density / .1) < 1e-3
# A mask's procedural can be triplanar. Its other sources break up in UV space, and stay sized to
# the tile when the mask still names the projection of the pattern it had before.
grain = next(l for l in mug.layers if l.id == mug_layer).masks.add()
grain.id, grain.source, grain.procedural = new_id(), 'PROCEDURAL', 'FBM'
grain.projection, grain.units, grain.feature_size = 'TRIPLANAR', 'PHYSICAL', .001
assert abs(grain.noise_scale - 1000) < .1, grain.noise_scale
grain.source = 'NOISE'
assert abs(grain.noise_scale - mug_density / .001) < .1, (grain.noise_scale, mug_density / .001)
physical.lock(mug)
assert abs(grain.feature_size - .001) < 1e-6, 'locking reads the size the same way'
stack_layer = next(l for l in mug.layers if l.id == mug_layer)
stack_layer.masks.remove(len(stack_layer.masks) - 1)

# A pattern may be coarser than a cell to the unit: stains on something ten units long.
for _ in range(3):
    stack_layer.masks.add()
stains, fine, soft = list(stack_layer.masks)[-3:]
for each, size in ((stains, 4.), (fine, .0005), (soft, .05)):
    each.id, each.source, each.procedural = new_id(), 'PROCEDURAL', 'GRUNGE_MEDIUM'
    each.projection, each.units, each.feature_size = 'TRIPLANAR', 'PHYSICAL', size
soft.source = 'NOISE'
prop.feature_size = mug_density / 900


def cells():
    return stains.noise_scale, fine.noise_scale, soft.noise_scale, prop.procedural_scale


assert np.allclose(cells(), (.25, 2000, mug_density / .05, 900), rtol=1e-4), cells()
# A file from before format 4 was seen with at least one cell and at most 512, and with noise
# under a triplanar mask counted to the unit. It keeps those cells, and its sizes say so.
project = scene.open_painter
project.format_version = 3
cache._migrate_angles(project)
assert np.allclose(cells(), (.25, 2000, mug_density / .05, 900), rtol=1e-4), 'saved with these cells, so seen with them'
project.format_version = 3
stains.noise_scale, fine.noise_scale, soft.noise_scale, prop.procedural_scale = 1, 512, 20, 512   # what it stored
next(l for l in truck.layers if l.id == truck_layer).masks[0].noise_scale = 512
cache._migrate_angles(project)
for _ in range(2):
    assert np.allclose(cells(), (1, 512, 20, 512), rtol=1e-4), cells()
    physical.sync(mug)
sizes = stains.feature_size, fine.feature_size, soft.feature_size, prop.feature_size
assert np.allclose(sizes, (1, 1 / 512, mug_density * .05, mug_density / 512), rtol=1e-4), sizes
assert abs(values(truck, truck_layer)['scale'] - t['scale']) < 1e-3, 'a size within those bounds was rewritten'
assert abs(values(truck, truck_layer)['mask'] - 512) < 1e-2, 'the other sets of the file are upgraded too'
fine.feature_size = .0005
cache._migrate_angles(project)
assert abs(fine.noise_scale - 2000) < .1, 'a file of the current format was changed'
# The file may open with its mesh out of the view, where nothing can be measured. The sizes are
# put right as soon as it can be, and nothing changes in the look until then or by it.
for each, size in ((stains, 4.), (fine, .0005), (soft, .05)):
    each.feature_size = size
prop.feature_size = mug_density / 900
stains.noise_scale, fine.noise_scale, soft.noise_scale, prop.procedural_scale = 1, 512, 20, 512
home = mug_object.users_collection[0]
home.objects.unlink(mug_object)
bpy.context.view_layer.update()
physical.forget()   # as in the Blender that opens it
project.format_version = 3
cache._migrate_angles(project)
assert mug.sizes_pending and not truck.sizes_pending, (mug.sizes_pending, truck.sizes_pending)
physical.sync(mug)
assert mug.sizes_pending and np.allclose(cells(), (1, 512, 20, 512), rtol=1e-4), cells()
home.objects.link(mug_object)
bpy.context.view_layer.update()
for _ in range(2):
    physical.sync(mug)
    assert not mug.sizes_pending and np.allclose(cells(), (1, 512, 20, 512), rtol=1e-4), cells()
sizes = stains.feature_size, fine.feature_size, soft.feature_size, prop.feature_size
assert np.allclose(sizes, (1, 1 / 512, mug_density * .05, mug_density / 512), rtol=1e-4), sizes
for _ in range(3):
    stack_layer.masks.remove(len(stack_layer.masks) - 1)
prop.feature_size = .1
for ts, layer_id in ((mug, mug_layer), (truck, truck_layer)):
    next(l for l in ts.layers if l.id == layer_id).masks[0].feature_size = .002
print('PHYSICAL_SCALE_OLDER_FILE_OK', flush=True)

# Resolution moves the texel size: the 2 cm blur becomes twice the texels at 1024.
before = m['blur']
mug.resolution = '1024'
assert abs(values(mug, mug_layer)['blur'] / before - 2) < 1e-3
mug.resolution = '512'
assert abs(values(mug, mug_layer)['blur'] - before) < 1e-3
print('PHYSICAL_SCALE_RESOLUTION_OK', flush=True)

# The surface changes: a scaled object re-resolves through the geometry dependency.
truck.preview_backend = 'LIVE'
material_manager.repair(truck)
ready(scene, truck)
assert dependencies.uses_geometry(truck)
before = values(truck, truck_layer)['scale']
truck_object.scale = (2., 2., 2.)
bpy.context.view_layer.update()
dependencies._candidates.add(scene.as_pointer())
dependencies.refresh(scene)
assert abs(values(truck, truck_layer)['scale'] / before - 2) < 1e-3, 'twice the size: twice the repeats per tile'
ready(scene, truck)
truck_object.scale = (1., 1., 1.)
bpy.context.view_layer.update()
dependencies._candidates.add(scene.as_pointer())
dependencies.refresh(scene)
assert abs(values(truck, truck_layer)['scale'] - before) < 1e-3
print('PHYSICAL_SCALE_GEOMETRY_OK', flush=True)

# Lock: an existing texture-unit material keeps its look and gains metre sizes.
plain = stack.add(mug, 'FILL', 'Rust')
plain_prop = stack.channel_for(plain, 'BASE_COLOR')
plain_prop.procedural, plain_prop.procedural_scale = 'VORONOI', 24.
dilate = plain_prop.effects.add()
dilate.kind, dilate.radius = 'DILATE', 6.
count = physical.lock(mug)
assert count >= 2 and plain_prop.units == 'PHYSICAL' and dilate.units == 'PHYSICAL'
assert abs(plain_prop.procedural_scale - 24.) < 1e-3 and abs(dilate.radius - 6.) < 1e-3, 'locking keeps the look'
assert abs(plain_prop.feature_size - mug_density / 24.) < 1e-6 and abs(dilate.physical_radius - 6 * physical.texel_size(mug)) < 1e-6
physical.unlock(mug)
assert plain_prop.units == 'TEXTURE' and abs(plain_prop.procedural_scale - 24.) < 1e-3
with bpy.context.temp_override(scene=scene):
    scene.open_painter.active_texture_set = 0
    assert bpy.ops.open_painter.physical_scale(action='LOCK') == {'FINISHED'}
assert plain_prop.units == 'PHYSICAL'
print('PHYSICAL_SCALE_LOCK_OK', flush=True)

# An unresolvable set is remembered too (0.9.7): a set landing on a material slot without faces
# used to copy the evaluated mesh on every panel redraw and refresh until the artist fixed it.
from open_painter.geometry import snapshots
crate_object = cube('Crate', 2.0)
crate_object.data.materials.append(None); crate_object.data.materials.append(None)
crate = sets.create(scene, 'Crate', 512)
crate.assignments.add().object, crate.assignments[0].slot_index = crate_object, 1
measured = []
original_targets = snapshots.targets
snapshots.targets = lambda ts: measured.append(ts.id) or original_targets(ts)
try:
    assert physical.density(crate) is None and physical.describe(crate) == 'Physical scale: assign a mesh'
    assert physical.expected(stack.channel_for(stack.add(crate, 'FILL', 'Paint'), 'BASE_COLOR'), crate) == {}
    physical.sync(crate)
    assert measured == [crate.id], f'an empty slot is measured once, not per call: {measured}'
    crate_object.data.polygons.foreach_set('material_index', np.ones(len(crate_object.data.polygons), np.int32))
    crate_object.data.update()
    bpy.context.view_layer.update()
    crate_density = physical.density(crate)
    assert crate_density and abs(crate_density / mug_density - 2) < 1e-3, (crate_density, mug_density, measured)
    assert measured == [crate.id, crate.id], 'faces moved onto the slot: measured again, once'
    assert 'Texel' in physical.describe(crate) and measured == [crate.id, crate.id]
finally:
    snapshots.targets = original_targets
print('PHYSICAL_SCALE_NEGATIVE_CACHE_OK', flush=True)

# A material authored on the mug re-normalizes on the truck when loaded.
from open_painter.smart_materials.serializer import save
from open_painter.smart_materials.loader import apply as load
archive = ROOT / '.blender-test' / 'physical-scale-material.zip'
if archive.exists():
    archive.unlink()
save(mug, archive)
start = len(truck.layers)
load(truck, archive)
rust = next(l for l in list(truck.layers)[start:] if l.name == 'Rust')
rust_prop = stack.channel_for(rust, 'BASE_COLOR')
assert rust_prop.units == 'PHYSICAL' and abs(rust_prop.feature_size - mug_density / 24.) < 1e-6
assert abs(rust_prop.procedural_scale - truck_density / rust_prop.feature_size) < 1e-2, \
    (rust_prop.procedural_scale, truck_density / rust_prop.feature_size)
assert abs(rust_prop.procedural_scale / 24. - 4) < 1e-2, 'the same rust spots are four times as many across the truck'
print('PHYSICAL_SCALE_PASS', flush=True)
# Most sets hold no Physical size: opening the file they came in does not measure their meshes.
unsized = sets.create(scene, 'Unsized', 512)
with patch.object(physical, 'density', side_effect=AssertionError('measured')):
    assert not physical.uses(unsized) and physical.keep_sizes(unsized) == 0

open_painter.unregister()
