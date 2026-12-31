"""The transparency choice of a fill's image, for the channels where it means something."""
from ..core.image_alpha import COVERAGE, IGNORE, OPACITY, VALUE, solid_file


def draw(layout, prop):
    image = prop.image
    if (prop.channel not in {'BASE_COLOR', 'OPACITY'} or image is None or prop.anchor or prop.projection == 'DECAL'
            or (image.has_data and solid_file(image))):
        return
    column = layout.column(align=True)
    if prop.channel == 'OPACITY':
        row = column.row(align=True)
        row.prop_enum(prop, 'image_alpha', COVERAGE, text='From Color')
        row.prop_enum(prop, 'image_alpha', VALUE, text='From Alpha')
        return
    column.label(text='Image Transparency')
    for value in (COVERAGE, OPACITY, IGNORE):
        column.prop_enum(prop, 'image_alpha', value)
