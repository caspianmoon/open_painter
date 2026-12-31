"""A see-through color texture keeps its own colors and makes the surface see-through.

A fill's texture used to be blended over the gray base wherever it was see-through, so glasses
and lashes exported in the wrong color and opaque. Real files, a real mesh and real exports.
"""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_painter
from open_painter.core import image_manager as images, layer_stack as stack, texture_set_manager as sets
from open_painter.core.image_alpha import COVERAGE, IGNORE, OPACITY, VALUE
from open_painter.evaluation.evaluator import LayerEvaluator
from open_painter.export import exporter
from open_painter.studio import bridge, session as sessions

# Blender only prints what goes wrong in a property's update; here it fails the test.
raised = []
sys.excepthook = lambda kind, error, trace: (raised.append(repr(error)), sys.__excepthook__(kind, error, trace))

open_painter.register()
scene = bpy.context.scene
project = scene.open_painter
SIDE = 256
GLASS, FRAME = np.array((.10, .60, .90)), np.array((.80, .20, .10))


def srgb(value):
    return np.where(value <= .0031308, value * 12.92, 1.055 * np.maximum(value, 1e-9) ** (1 / 2.4) - .055)


def picture(folder, name, alpha, bits=8, rgb=True):
    """A PNG on disk, as an artist brings it: left half glass, right half solid frame."""
    data = np.ones((SIDE, SIDE, 4), np.float32)
    data[:, :SIDE // 2, :3], data[:, SIDE // 2:, :3] = GLASS, FRAME
    data[:, :SIDE // 2, 3] = alpha
    made = bpy.data.images.new('made ' + name, SIDE, SIDE, alpha=rgb, float_buffer=bits == 16)
    made.pixels.foreach_set(data.ravel())
    settings = scene.render.image_settings
    settings.file_format, settings.color_mode, settings.color_depth = 'PNG', 'RGBA' if rgb else 'RGB', str(bits)
    path = Path(folder) / name
    made.filepath_raw, made.file_format = str(path), 'PNG'
    made.save()
    bpy.data.images.remove(made)
    return bpy.data.images.load(str(path))


def plane(name):
    bpy.ops.mesh.primitive_plane_add(size=2)
    obj = bpy.context.object
    obj.name = name
    return obj


def texture_set(name):
    ts = sets.create(scene, name, 512)
    sets.assign(scene, ts, plane(name))
    ts.preview_backend = 'CPU'
    ts.export.follow_target = False
    return ts


def published(ts, channel):
    LayerEvaluator(scene).evaluate_texture_set(ts.id)
    return images.pixels(images.output(ts, channel).image)


def exported(ts, folder, preset):
    ts.export.preset, ts.export.directory = preset, str(Path(folder) / f'{ts.name} {preset}')
    Path(ts.export.directory).mkdir()
    result = {}
    for path in exporter.export(bpy.context, ts, ts.export):
        image = bpy.data.images.load(str(path))
        image.colorspace_settings.name = 'Non-Color'
        image.alpha_mode = 'CHANNEL_PACKED'
        result[path.stem.removeprefix(ts.name + '_')] = images.pixels(image)
        bpy.data.images.remove(image)
    return result


glass, frame = (256, 100), (256, 400)      # texels inside each half at 512
NEAR = 1.5 / 255


def near(actual, expected, message):
    np.testing.assert_allclose(actual, expected, atol=NEAR, err_msg=message)


def pair(layer):
    return stack.channel_for(layer, 'BASE_COLOR'), stack.channel_for(layer, 'OPACITY')


def passed(name):
    assert not raised, (name, raised)
    print(f'SEE_THROUGH {name}: PASS', flush=True)


with TemporaryDirectory(prefix='op-see-through-') as folder:
    see_through, solid = picture(folder, 'glasses.png', .25), picture(folder, 'solid.png', 1.)
    fine = picture(folder, 'glasses 16.png', .25, bits=16)
    no_alpha = picture(folder, 'no alpha.png', 1., rgb=False)
    stored = images.pixels(see_through)
    colors = stored[128, 50, :3], stored[128, 200, :3]

    # The fault: a see-through texture on an otherwise empty stack, in every preset.
    ts = texture_set('Glasses')
    layer = stack.add(ts, 'FILL')
    base, opacity = pair(layer)
    base.image = see_through
    assert (base.image_alpha, opacity.image_alpha, opacity.enabled) == (OPACITY, VALUE, True)
    assert opacity.image == see_through
    files = exported(ts, folder, 'BLENDER')
    for texel, color, alpha in ((glass, colors[0], .25), (frame, colors[1], 1.)):
        near(files['BaseColor'][texel][:3], color, 'the exported color is not the texture\'s')
        near(files['Opacity'][texel][:3], alpha, 'the exported opacity is not the texture\'s alpha')
    for preset, name in (('UNITY', 'BaseColor'), ('UNREAL', 'BaseColor'), ('UNITY_URP', 'BaseMap'),
                         ('UNITY_HDRP', 'BaseColorMap'), ('GODOT', 'BaseColorOpacity'), ('GLTF', 'BaseColorOpacity')):
        found = exported(ts, folder, preset)[name]
        near(found[glass], (*colors[0], .25), f'{preset}: the see-through half')
        near(found[frame], (*colors[1], 1.), f'{preset}: the solid half')
    passed('exports')

    # The target export says what the alpha is, and asks for a format that keeps it.
    project.target, project.export_directory, project.export_mesh = 'UNREAL', str(Path(folder) / 'target'), False
    bpy.ops.open_painter.export_target()
    described = json.loads((Path(folder) / 'target/Glasses_manifest.json').read_text())['files'][0]
    assert (described['map'], described['alpha'], described['compression']) == ('BaseColor', 'opacity', 'BC7'), described
    project.target = 'BLENDER'
    passed('manifest')

    # Opacity lies where the color lies, and goes away with the image that brought it.
    base.scale, base.rotation, base.tiling = (.5, .75), .2, 'NONE'
    assert tuple(opacity.scale) == (.5, .75) and abs(opacity.rotation - .2) < 1e-6 and opacity.tiling == 'NONE'
    base.scale, base.rotation, base.tiling = (1, 1), 0, 'REPEAT'
    base.image = fine
    assert opacity.image == fine and base.image_alpha == OPACITY
    near(published(ts, 'OPACITY')[glass][0], .25, '16-bit alpha')
    near(srgb(published(ts, 'BASE_COLOR')[glass][:3]), srgb(np.array(images.pixels(fine)[128, 50, :3]) / .25),
         '16-bit color')
    for replacement in (solid, no_alpha, None):
        base.image = see_through
        base.image = replacement
        assert (base.image_alpha, opacity.image_alpha, opacity.enabled, opacity.image) == (COVERAGE, COVERAGE, False, None)
        near(published(ts, 'OPACITY')[glass][0], 1, 'the surface stayed see-through')
    passed('replacing')

    # The choice stays the artist's.
    base.image = see_through
    base.image_alpha = COVERAGE
    assert not opacity.enabled and opacity.image is None
    mixed = published(ts, 'BASE_COLOR')[glass][:3]
    linear = np.where(colors[0] <= .04045, colors[0] / 12.92, ((colors[0] + .055) / 1.055) ** 2.4)
    np.testing.assert_allclose(mixed, .25 * linear + .75 * .5, atol=2e-3, err_msg='files from before must look the same')
    base.image_alpha = IGNORE
    near(srgb(published(ts, 'BASE_COLOR')[glass][:3]), colors[0], 'ignored alpha')
    assert not opacity.enabled
    base.image = None
    base.image_alpha = COVERAGE
    opacity.enabled, opacity.value = True, .6
    base.image = see_through
    assert base.image_alpha == OPACITY and opacity.image is None and abs(opacity.value - .6) < 1e-6
    passed('choices')

    # A copy keeps what it shows, and a saved material only names the setting where it is used.
    base.image, opacity.enabled = None, False
    base.image = see_through
    copy = stack.duplicate(ts, stack.index_of(ts, layer.id))
    copy = next(item for item in ts.layers if item.name.endswith('Copy'))
    assert [prop.image_alpha for prop in pair(copy)] == [OPACITY, VALUE] and pair(copy)[1].enabled
    from open_painter.smart_materials import loader, serializer
    saved = Path(folder) / 'Glasses.openpaintmaterial'
    layer = next(item for item in ts.layers if not item.name.endswith('Copy'))
    serializer.save(ts, saved)
    other = texture_set('Loaded')
    loader.apply(other, saved)
    kept = [[prop.image_alpha for prop in pair(item)] for item in other.layers if item.type == 'FILL']
    assert kept and all(item == [OPACITY, VALUE] for item in kept), kept
    plain = texture_set('Plain')
    stack.channel_for(stack.add(plain, 'FILL'), 'BASE_COLOR').image = solid
    serializer.save(plain, Path(folder) / 'Plain.openpaintmaterial')
    from open_painter.smart_materials.format import read
    assert 'image_alpha' not in json.dumps(read(Path(folder) / 'Plain.openpaintmaterial')[0])
    passed('copies and saved materials')

    # A mark on top of other layers still shows them, and a solid set keeps a solid color map.
    decal = texture_set('Sticker')
    under = stack.add(decal, 'FILL', 'Paint')
    stack.channel_for(under, 'BASE_COLOR').color = (.2, .2, .2, 1)
    mark = stack.add(decal, 'FILL', 'Mark')
    pair(mark)[0].image = see_through
    assert pair(mark)[0].image_alpha == COVERAGE and not pair(mark)[1].enabled
    np.testing.assert_allclose(published(decal, 'BASE_COLOR')[glass][:3], .25 * linear + .75 * .2, atol=2e-3)
    for preset in ('UNITY', 'UNREAL'):
        assert exported(decal, folder, preset)['BaseColor'][..., 3].min() == 1
    # Hidden, the layer below no longer shows: the image is the surface again.
    pair(mark)[0].image = None
    under = next(item for item in decal.layers if item.name == 'Paint')
    under.visible = False
    mark = next(item for item in decal.layers if item.name == 'Mark')
    pair(mark)[0].image = see_through
    assert pair(mark)[0].image_alpha == OPACITY
    passed('stickers')

    # A solid texture with an empty background around its islands is not a see-through one.
    body = texture_set('Body')
    mesh = body.assignments[0].object.data
    for loop in mesh.uv_layers.active.data:
        loop.uv = (.55 + .4 * loop.uv[0], .1 + .8 * loop.uv[1])     # only the solid half
    fill = stack.add(body, 'FILL')
    empty_background = picture(folder, 'body.png', 0.)
    pair(fill)[0].image = empty_background
    assert pair(fill)[0].image_alpha == COVERAGE and not pair(fill)[1].enabled
    passed('empty background')

    # Picked on a fill that is already projected from the sides, in a set of another resolution
    # than the check reads the mesh in: recognised, and the set still evaluates at its own size.
    sides = texture_set('Sides')
    fill = stack.add(sides, 'FILL')
    pair(fill)[0].projection = 'TRIPLANAR'
    pair(fill)[0].image = see_through
    assert pair(sides.layers[-1])[0].image_alpha == OPACITY and pair(sides.layers[-1])[1].projection == 'TRIPLANAR'
    assert published(sides, 'OPACITY').shape[:2] == (512, 512)
    passed('triplanar')

    # The choice stands under the image wherever it means something, and nowhere else.
    from open_painter.ui import transparency
    from ui_layout_recorder import Recorder

    def buttons(prop):
        layout = Recorder()
        transparency.draw(layout, prop)
        return [data['value'] for kind, data in layout.items if kind == 'prop_enum']
    drawn = texture_set('Drawn')
    layer = stack.add(drawn, 'FILL')
    base, opacity = pair(layer)
    assert buttons(base) == []
    base.image = see_through
    base, opacity = pair(drawn.layers[-1])
    assert buttons(base) == [COVERAGE, OPACITY, IGNORE] and buttons(opacity) == [COVERAGE, VALUE]
    assert buttons(stack.channel_for(drawn.layers[-1], 'ROUGHNESS')) == []
    base.projection = 'DECAL'
    assert buttons(base) == []
    base.projection = 'UV'
    base.image = picture(folder, 'no-alpha.png', 1., rgb=False)
    assert buttons(base) == []
    passed('buttons')

    # The live engine shows what the export writes.
    from engine_parity import compare, ready
    from open_painter.core import material_manager
    from open_painter.evaluation.engine import runtime
    runtime.PRECISE = True
    live = texture_set('Live')
    pair(stack.add(live, 'FILL'))[0].image = see_through
    live.preview_backend = 'LIVE'
    material_manager.repair(live)
    fade = picture(folder, 'fade.png', np.linspace(0, 1, SIDE // 2))       # every alpha there is
    for image in (see_through, fade):
        for tiling, projection, use in (('REPEAT', 'UV', OPACITY), ('NONE', 'UV', OPACITY), ('REPEAT', 'TRIPLANAR', OPACITY),
                                        ('REPEAT', 'UV', IGNORE), ('REPEAT', 'UV', COVERAGE)):
            shown = pair(live.layers[0])[0]
            shown.image = image
            shown.image_alpha, shown.tiling, shown.projection = use, tiling, projection
            shown.offset = (.2, .1)
            ready(scene, live)
            compare(f'{image.name} {tiling} {projection} {use}', scene, live)
            ready(scene, live)
    passed('live engine')

    # An assistant that gives a model its texture gets the same surface; undoing gives all of it back.
    class Line:
        sent = []

        def send(self, message):
            self.sent.append(message)

        poll = close = lambda self: []

    asked = texture_set('Asked')
    project.active_texture_set = len(project.texture_sets) - 1
    bridge.connection, bridge.session = Line(), sessions.Session(bpy.context, {'SET', 'SCENE'}, asked.id)

    def call(tool, **args):
        call.count += 1
        result = bridge.dispatch({'id': f'{call.count:032x}', 'tool': tool, 'args': args})
        while result is None:
            bridge.advance()
            if bridge.job is None:
                result = bridge.connection.sent[-1]['result']
        assert 'error' not in result, (tool, result['error'])
        return result
    call.count = 0
    result = call('edit_stack', summary='Glasses', operations=[
        {'op': 'add_layer', 'id': 'new:glass', 'name': 'Glass', 'channels': {'BASE_COLOR': {'image': see_through.name}}}])
    base, opacity = pair(asked.layers[0])
    assert (base.image_alpha, opacity.image_alpha, opacity.enabled) == (OPACITY, VALUE, True), result
    assert any('Opacity' in note for note in result['notes']), result
    call('edit_stack', summary='Cover', operations=[
        {'op': 'set', 'layer': 'new:glass', 'channel': 'BASE_COLOR', 'values': {'image_alpha': COVERAGE}}])
    base, opacity = pair(asked.layers[0])
    assert base.image_alpha == COVERAGE and not opacity.enabled and opacity.image is None
    call('undo_change')
    base, opacity = pair(asked.layers[0])
    assert (base.image_alpha, opacity.image_alpha, opacity.enabled) == (OPACITY, VALUE, True)
    passed('assistant')
print('SEE_THROUGH_TEXTURES: PASS', flush=True)
