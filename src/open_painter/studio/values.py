"""Turn an assistant's plain values into validated property values, and describe the properties.

Everything is checked against the add-on's own registered property definitions, so a new field
on a layer, mask or filter is available here without another schema.
"""

import math
import sys
from pathlib import Path

import bpy

# Identity, bookkeeping and derived state. These change through operations, never directly.
INTERNAL = frozenset(
    """id layer_id type channel channels masks effects order dirty expanded active_mask active_effect
    opacity_percent master_controls master_factor master_scale surface_id surface_family surface_role
    director_recipe aging_role cache stroke_key paint_link module_id module_version module_source
    module_instance module_name module_detached decal_object_name image_name detail_image_name
    source_metadata material_source_id material_provenance schema_version raster_signature region_id
    region_faces region_topology region_provenance object_name collection_name material_name
    physical_mapping_version physical_meters_per_unit physical_provenance update_serial provenance
    error rna_type id_data name_full mesh_map folder_id state_data environment_base usage_base
    maintenance_base active_period active_event parent_id last_report last_report_detail
    padding_migrated directory follow_target active_high age_value""".split()
)
STORES = {
    "Image": "images",
    "Object": "objects",
    "Collection": "collections",
    "Material": "materials",
    "NodeTree": "node_groups",
}
FONT_DIRS = {
    "darwin": ("/System/Library/Fonts", "/Library/Fonts", "~/Library/Fonts"),
    "win32": ("C:/Windows/Fonts", "~/AppData/Local/Microsoft/Windows/Fonts"),
}.get(sys.platform, ("/usr/share/fonts", "/usr/local/share/fonts", "~/.local/share/fonts"))
_fonts = None


class ToolError(ValueError):
    """A message the assistant may read: it names fields and choices, never paths."""


def fonts():
    """Installed font names to files. A request names a font; it can never name a path."""
    global _fonts
    if _fonts is None:
        _fonts = {}
        for folder in FONT_DIRS:
            root = Path(folder).expanduser()
            if root.is_dir():
                for path in sorted(root.rglob("*")):
                    if path.suffix.lower() in {".ttf", ".otf", ".ttc"}:
                        _fonts.setdefault(path.stem, str(path))
    return _fonts


def font(name):
    if not name:
        return ""
    wanted = name.lower().replace(" ", "").replace("-", "")
    for key, path in fonts().items():
        if key.lower().replace(" ", "").replace("-", "") == wanted:
            return path
    close = [key for key in fonts() if wanted[:5] in key.lower().replace(" ", "")][:8]
    raise ToolError(
        f"No installed font named {name}."
        + (f" Similar: {', '.join(close)}." if close else " See describe_fields topic 'text'.")
    )


def linear(value):
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def color(text, path="color"):
    """'#rrggbb' as linear RGBA, the space Open Painter's color fields use."""
    if type(text) is not str or len(text) != 7 or text[0] != "#":
        raise ToolError(f"{path}: use a hex color such as #2f6f73")
    try:
        return [linear(int(text[i : i + 2], 16) / 255) for i in (1, 3, 5)] + [1.0]
    except ValueError:
        raise ToolError(f"{path}: use a hex color such as #2f6f73") from None


def rna_of(identifier):
    cls = bpy.types.PropertyGroup.bl_rna_get_subclass_py(identifier)
    if cls is None:
        raise ToolError("This part of Open Painter is not available")
    return cls.bl_rna


def editable(rna):
    # A class that declares ``name`` lists Blender's built-in one as well; its own comes last.
    for prop in {item.identifier: item for item in rna.properties}.values():
        if prop.identifier in INTERNAL or prop.identifier.startswith("fill_"):
            continue
        if prop.type == "COLLECTION" or (prop.is_readonly and prop.type != "POINTER"):
            continue
        yield prop


def datablock(prop, value, path):
    if value is None or value == "":
        return None
    store = STORES.get(prop.fixed_type.identifier)
    if store is None or type(value) is not str:
        raise ToolError(f"{path}: give the name of an existing {prop.fixed_type.name.lower()}")
    found = getattr(bpy.data, store).get(value)
    if found is None:
        raise ToolError(f"{path}: no {prop.fixed_type.name.lower()} is named {value}")
    return found


def scalar(prop, value, path):
    if prop.type == "BOOLEAN":
        if type(value) is not bool:
            raise ToolError(f"{path}: expected true or false")
        return value
    if prop.type == "INT":
        if type(value) is float and value.is_integer():
            value = int(value)
        if type(value) is not int:
            raise ToolError(f"{path}: expected a whole number")
    elif type(value) not in (int, float) or not math.isfinite(value):
        raise ToolError(f"{path}: expected a number")
    if not prop.hard_min <= value <= prop.hard_max:
        raise ToolError(f"{path}: must be from {prop.hard_min:g} to {prop.hard_max:g}")
    return float(value) if prop.type == "FLOAT" else value


def convert(prop, value, path):
    if prop.type in {"BOOLEAN", "INT", "FLOAT"}:
        if not prop.is_array:
            return scalar(prop, value, path)
        if prop.subtype in {"COLOR", "COLOR_GAMMA"} and type(value) is str:
            value = color(value, path)
            if prop.subtype == "COLOR_GAMMA":
                value = [
                    1.055 * v ** (1 / 2.4) - 0.055 if v > 0.0031308 else v * 12.92 for v in value
                ]
            value = value[: prop.array_length]
        if type(value) is not list or len(value) != prop.array_length:
            raise ToolError(f"{path}: expected {prop.array_length} values")
        return [scalar(prop, item, f"{path}[{i}]") for i, item in enumerate(value)]
    if prop.type == "ENUM":
        choices = [item.identifier for item in prop.enum_items]
        if type(value) is not str or (choices and value not in choices):
            raise ToolError(f"{path}: choose one of {', '.join(choices) or 'the listed names'}")
        return value
    if prop.type == "STRING":
        if type(value) is not str or len(value) > 4000 or "\x00" in value:
            raise ToolError(f"{path}: expected text")
        if prop.identifier == "font":
            return font(value)
        if prop.subtype in {"FILE_PATH", "DIR_PATH", "FILE_NAME"}:
            raise ToolError(f"{path}: files are chosen in Blender")
        return value
    raise ToolError(f"{path}: not editable here")


def merge(record, rna, values, path, denied=()):
    """Write validated ``values`` into a detached document ``record`` of type ``rna``."""
    if type(values) is not dict:
        raise ToolError(f"{path}: expected an object of fields")
    known = {prop.identifier: prop for prop in editable(rna)}
    for name, value in values.items():
        prop = known.get(name)
        if prop is None or name in denied:
            near = [key for key in known if name.split("_")[0] in key][:6]
            raise ToolError(
                f"{path}: no editable field {name}" + (f"; see {', '.join(near)}" if near else "")
            )
        where = f"{path}.{name}"
        if prop.type == "POINTER":
            if prop.fixed_type.identifier.startswith("OP_"):
                merge(record[name], prop.fixed_type, value, where)
            else:
                record[name] = datablock(prop, value, where)
        else:
            record[name] = convert(prop, value, where)
    return record


def assign(group, values, path, denied=()):
    """The same rules for a live property group, all checked before the first write."""
    checked = merge({}, group.bl_rna, values, path, denied)
    for name, value in checked.items():
        setattr(group, name, value)


def short(number):
    return f"{number:g}" if abs(number) < 1e6 else ("-" if number < 0 else "") + "any"


def describe(rna):
    """One compact line per field: what it takes, its default and what it does."""
    lines = []
    for prop in editable(rna):
        unit = {"ROTATION": " radians", "LENGTH": " scene units"}.get(getattr(prop, "unit", ""), "")
        default = getattr(prop, "default", None)
        if prop.type == "POINTER":
            name = prop.fixed_type.identifier
            kind = "fields, see its own topic" if name.startswith("OP_") else f"name of a {name}"
            default = None
        elif prop.type == "ENUM":
            kind = " | ".join(item.identifier for item in prop.enum_items)
        elif prop.type == "STRING":
            kind = "installed font name" if prop.identifier == "font" else "text"
        elif prop.type == "BOOLEAN":
            kind = "true | false"
        else:
            kind = f"{short(prop.hard_min)} to {short(prop.hard_max)}{unit}"
            if prop.is_array:
                kind = f"{prop.array_length} values, each {kind}"
                default = [round(v, 4) for v in prop.default_array]
                if prop.subtype in {"COLOR", "COLOR_GAMMA"}:
                    kind = "#rrggbb, or " + kind
            elif type(default) is float:
                default = round(default, 5)
        note = prop.description or prop.name
        if note.lower() in {prop.identifier, prop.identifier.replace("_", " ")}:
            note = ""
        lines.append(
            f"{prop.identifier}: {kind}"
            + (f" = {default}" if default not in (None, "") else "")
            + (f". {note}" if note else "")
        )
    return lines
