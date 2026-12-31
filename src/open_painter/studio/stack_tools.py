"""Layer-stack tools for paired assistants.

Edits run on a detached document, are validated as a whole and land as one change. A failure
restores the stack. Locked content and the artist's own painting never change.
"""

import json
import math
from collections import Counter

import bpy
import numpy as np

from ..authoring import assets, commands, document, schema, transactions
from ..core import image_alpha
from ..evaluation.anchors import CONSUMER_FIELDS, GROUP_SUFFIX, OUTPUT_SUFFIX
from ..painting import surface_path
from ..painting.surface_path import surface
from ..utils.ids import new_id
from . import artwork, mask_sources, pattern_levels
from .contract import ACTIONS, CHANNELS, OPERATIONS, check
from .session import content, sign, stroke_state
from .values import ToolError, assign, convert, describe, editable, fonts, merge, message, rna_of

# Director commands that need nothing but the stack: no generated images and no region catalog.
COMMANDS = tuple(
    spec
    for spec in schema.COMMANDS
    if spec["properties"]["op"]["enum"][0]
    in {
        "create_surface",
        "create_bands",
        "patch_surface",
        "add_layer",
        "set_layer",
        "set_channel",
        "add_mask",
        "set_mask",
        "set_field",
        "add_filter",
        "set_filter",
        "connect_anchor",
    }
)
ANCHORS = frozenset(CONSUMER_FIELDS.values())  # fields that hold the id of an anchor
VALUE_CHANNELS = ("ROUGHNESS", "METALLIC", "HEIGHT", "AO", "OPACITY")


# ---- reading ----------------------------------------------------------------------------


# How a baked map joins what a stack makes of the same channel, wherever its layer sits.
BAKED_BLEND = dict(NORMAL="NORMAL_COMBINE", AO="MULTIPLY")


def image_name(value):
    """The name of an image a record holds, as the datablock or as its saved reference."""
    if isinstance(value, dict):
        return value.get("name")
    return getattr(value, "name", None)


def baked_shown(ts):
    """The baked maps a material can show as they are: {kind: image}."""
    return {
        entry.kind: entry.image
        for entry in ts.baked_maps
        if entry.kind in BAKED_BLEND and entry.image
    }


def baked_unshown(ts):
    """The kinds of baked_shown that no layer of the stack shows."""
    baked = baked_shown(ts)
    for layer in ts.layers:
        for prop in layer.channels:
            if prop.enabled and prop.image is not None and prop.image == baked.get(prop.channel):
                baked.pop(prop.channel)
    return list(baked)


def readable(value):
    if hasattr(value, "bl_rna"):
        return value.name
    if isinstance(value, float):
        return round(value, 5)
    if isinstance(value, list):
        return [readable(item) for item in value]
    return value


def changed_fields(record, rna, base):
    """Editable fields that differ from ``base``, nested groups included."""
    result = {}
    for prop in editable(rna):
        name = prop.identifier
        if name not in record:
            continue
        value = record[name]
        if isinstance(value, dict):
            inner = changed_fields(value, prop.fixed_type, base.get(name) or {})
            if inner:
                result[name] = inner
        elif readable(value) != readable(base.get(name)):
            result[name] = (
                value.replace("\\", "/").rpartition("/")[2] if name == "font" else readable(value)
            )
    return result


def hex_color(values):
    """Linear RGB as the '#rrggbb' an assistant writes."""
    return "#" + "".join(
        f"{round(255 * (v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)):02x}"
        for v in (min(max(float(v), 0.0), 1.0) for v in values[:3])
    )


def asset_of(layer):
    """The library ID a folder was built from, or '' for an ordinary layer."""
    from ..smart_materials.composer import CATALOG, MODULES

    source = layer.get("module_source", "") if isinstance(layer, dict) else layer.module_source
    name = source[len("catalog:") :] if source.startswith("catalog:") else ""
    return f"material:{name}" if name in CATALOG else f"module:{name}" if name in MODULES else ""


def control_kind(control):
    return {"color": "color", "bool": "on/off", "multiplier": "multiplier"}.get(
        control.kind, "amount"
    )


def controls_view(ts, folder):
    """A smart material's master controls with their current values."""
    from ..smart_materials import controls as master

    result = []
    for binding in master.bindings(ts, folder):
        control = binding.control
        entry = dict(name=control.label, kind=control_kind(control))
        if not binding.ok:
            entry["unavailable"] = binding.reason
        elif control.kind == "color":
            entry["value"] = hex_color(binding.value)
        elif control.kind == "bool":
            entry["value"] = bool(binding.value)
        else:
            value = master.read(fitted(ts, binding)) if control.computed else binding.value
            entry["value"] = round(float(value), 4)
            if control.kind == "multiplier":
                entry["range"] = "times the authored value: 1 is as designed, 0 to 4 is useful"
            elif control.computed:
                entry["range"] = [0, 1]
            else:
                # The slider's range in Blender: what an amount means for this control.
                prop = binding.owner.bl_rna.properties[binding.field]
                entry["range"] = [round(prop.soft_min, 4), round(prop.soft_max, 4)]
        if control.description:
            entry["description"] = control.description
        result.append(entry)
    return result


def set_controls(ts, folder, values, path="controls"):
    """Turn a smart material's master controls, exactly as its sliders do in Blender."""
    from ..smart_materials import controls as master

    if type(values) is not dict:
        raise ToolError(f"{path}: expected control names with values")
    if not values:
        return
    found = {binding.control.label: binding for binding in master.bindings(ts, folder)}
    if not found:
        raise ToolError(
            f"{path}: {folder.name} is not a library smart material, so it has no master "
            "controls. Set the fields of its layers instead."
        )
    by_name = {label.lower(): label for label in found}
    for name, value in values.items():
        label = by_name.get(str(name).strip().lower())
        if label is None:
            raise ToolError(f"{path}: no control {name}; this material has {', '.join(found)}")
        binding, where = found[label], f"{path}.{label}"
        if not binding.ok:
            raise ToolError(f"{where}: {binding.reason}")
        control = binding.control
        if control.computed:
            top = 1 if control.kind == "factor" else 32
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= top:
                raise ToolError(f"{where}: expected a number from 0 to {top}")
            master.write(fitted(ts, binding), float(value))
        else:
            prop = binding.owner.bl_rna.properties[binding.field]
            setattr(binding.owner, binding.field, convert(prop, value, where))


def pattern(owner):
    """(field, counted per scene unit) of the pattern a channel or mask repeats, or None.

    A pattern has one size: a procedural repeats its own scale times the projection's, so
    sizing both would size it twice, and an image that is no pattern (a baked map) has none.
    """
    world = owner.projection == "TRIPLANAR"
    if owner.bl_rna.identifier == "OP_Channel":
        if owner.detail_image:
            return "scale", world
        return ("procedural_scale", world) if owner.procedural else None
    if owner.source == "FILL":
        return ("scale", world) if owner.image else None
    if owner.source == "PROCEDURAL":
        return "noise_scale", world
    # A generator breaks up in UV space, whatever projection its mask names.
    return ("noise_scale", False) if owner.source in {"GENERATOR", "NOISE"} else None


# The fields that decide how large a pattern comes out.
SIZING = {
    "procedural", "procedural_scale", "noise_scale", "units", "feature_size", "scale", "projection",
    "material_period_m",
}  # fmt: skip
SIDES = (1024, 2048, 4096, 8192)  # resolutions a pattern too fine for this one may ship at


def length(value, metres):
    """A scene length as an assistant can judge it: real units once the model's size is known."""
    if not metres:
        return f"{value:.2g} scene units"
    millimetres = value * metres * 1000
    return f"{millimetres:.2g} mm" if millimetres < 100 else f"{millimetres / 1000:.2g} m"


def titles(ts):
    """What to call each layer so that no two are called the same: {ID: title}.

    Folders often hold layers of the same name, such as Worn edges in every material. Those are
    called by their folder too, and by their ID where that is not enough.
    """
    folders = {layer.id: layer.name for layer in ts.layers}
    result = {layer.id: layer.name for layer in ts.layers}
    for longer in (
        lambda layer: f"{folders.get(layer.parent_id, 'Top level')} > {layer.name}",
        lambda layer: f"{layer.name} ({layer.id})",
    ):
        uses = Counter(result.values())
        for layer in ts.layers:
            if uses[result[layer.id]] > 1:
                result[layer.id] = longer(layer)
    return result


def too_fine(texels, needed, resolution, advised):
    """What to do about a pattern whose marks are thinner than a texel, or nothing."""
    if texels >= 0.975 * needed:
        return ""
    side = next((side for side in SIDES if texels * side / resolution >= 0.975 * needed), None)
    where = f"this resolution, it reads from {side} or" if side else "any resolution, it reads"
    return f": too fine to draw at {where} with cells {advised} wide"


def resized(before, after):
    """The owners whose pattern differs between two snapshots: {(layer id, channel or mask id)}."""

    def patterns(snapshot):
        return {
            (layer["id"], owner.get("channel") or owner["id"]): {
                key: owner.get(key) for key in SIZING
            }
            for layer in snapshot["layers"]
            for owner in (*layer["channels"], *layer["masks"])
        }

    was = patterns(before)
    return {key for key, value in patterns(after).items() if was.get(key) != value}


def pattern_sizes(ts, touched):
    """How large the patterns an edit wrote come out on this model: {layer and channel or mask: size}.

    A pattern is sized in cells per UV tile, or per scene unit when it is triplanar. Neither
    says whether 40 is grain or a handful of blotches here, nor whether its marks are wide enough
    for this texture to draw them, so every edit answers that.
    """
    from ..evaluation import physical
    from ..texture_engine import procedurals
    from .scene_tools import declared_size

    texel = physical.texel_size(ts)
    if not touched or texel is None:
        return {}
    metres = declared_size(ts).get("real_size", {}).get("metres_per_unit")
    sizes = {}
    called = titles(ts)
    for layer in ts.layers:
        title = called[layer.id]
        owners = [(f"{title} {prop.channel}", prop) for prop in layer.channels if prop.enabled]
        owners += [(f"{title} mask {n}", mask) for n, mask in enumerate(layer.masks, 1)]
        for name, owner in owners:
            identity = (layer.id, getattr(owner, "channel", "") or owner.id)
            found = pattern(owner) if identity in touched else None
            if (
                found is None
                or found[0] == "scale"
                or owner.projection == "DECAL"
                or getattr(owner, "source", "") == "GENERATOR"
            ):
                continue
            # Noise reads no projection of its own, and a stretched pattern is judged across.
            noise = getattr(owner, "source", "") == "NOISE"
            kind = "NOISE" if noise else owner.procedural
            if owner.material_mapping_version:
                cell = owner.material_period_m / owner.material_meters_per_unit
            else:
                tile = 1.0 if found[1] else texel * int(ts.resolution)
                cell = tile / (getattr(owner, found[0]) * (1.0 if noise else max(owner.scale)))
            texels = cell / texel
            needed = procedurals.texels_per_cell(kind, getattr(owner, "black", 0.0))
            text = f"{kind} cells {length(cell, metres)} wide"
            if owner.material_mapping_version:
                text += " (material_period_m)"
            # Rounded up, so that a size taken from here is not again a little too fine.
            advised = length(needed * texel * 1.05, metres)
            text += f", {texels:.2g} texels" + too_fine(texels, needed, int(ts.resolution), advised)
            sizes[name] = text
    return dict(list(sizes.items())[:12])


def fit_patterns(ts, fresh, world, flat):
    """Size the patterns of newly built library layers to this model.

    A triplanar pattern repeats per scene unit, so it takes ``world``: the library is drawn for
    a model two units across and would come out far too coarse on a small one. A pattern that
    repeats per UV tile already follows the model and takes ``flat``, the caller's own choice.
    """
    for layer in ts.layers:
        if layer.id not in fresh:
            continue
        for owner in (*layer.channels, *layer.masks):
            found = pattern(owner)
            factor = 1 if found is None else world if found[1] else flat
            if factor == 1:
                continue
            field = found[0]
            prop, value = owner.bl_rna.properties[field], getattr(owner, field)
            if getattr(prop, "array_length", 0):
                setattr(
                    owner,
                    field,
                    [min(max(v * factor, prop.hard_min), prop.hard_max) for v in value],
                )
            else:
                setattr(owner, field, min(max(value * factor, prop.hard_min), prop.hard_max))


def turn_patterns(ts, fresh, angle):
    """Turn the grain of newly built library layers counter-clockwise by ``angle`` radians.

    ``rotation`` turns the coordinates a pattern is read at, so the pattern turns the other way.
    A generator's breakup has no direction to turn.
    """
    for layer in ts.layers:
        if layer.id not in fresh:
            continue
        for owner in (*layer.channels, *layer.masks):
            if pattern(owner) and getattr(owner, "source", "") != "GENERATOR":
                owner.rotation -= angle


def fitted(ts, binding):
    """A pattern-size control counted from this model's fit: 1 is the size fit_patterns gave.

    The control multiplies the recipe's authored value, drawn for a model two units across.
    Counted from that, the fitted size of a small model reads as 8 and a plain 1 undoes it.
    """
    from dataclasses import replace

    from .scene_tools import fit

    control, factor = binding.control, fit(ts)
    if not (binding.ok and control.computed and control.mode == "scale") or factor == 1:
        return binding
    members = []
    for owner, member, base in binding.members:
        if not member.part and pattern(owner) == (member.field, True):
            base = [v * factor for v in base] if isinstance(base, (list, tuple)) else base * factor
        members.append((owner, member, base))
    return replace(binding, members=members)


def mask_view(mask, full=False):
    base = dict(id=mask["id"], name=mask["name"], source=mask["source"], enabled=mask["enabled"])
    if mask["parent_id"]:
        base["group"] = mask["parent_id"]
    if full:
        base["values"] = changed_fields(mask, rna_of("OP_Mask"), document.defaults("OP_Mask"))
    return base


def layer_view(layer, full=False):
    result = dict(id=layer["id"], name=layer["name"], kind=layer["type"], parent=layer["parent_id"])
    if layer["type"] == "FOLDER" and asset_of(layer):
        result["asset"] = asset_of(layer)
    channels = [prop for prop in layer["channels"] if prop["enabled"]]
    if not full:
        result.update(
            visible=layer["visible"],
            opacity=round(layer["opacity"], 4),
            channels=[prop["channel"] for prop in channels] if layer["type"] != "FOLDER" else [],
            masks=[mask_view(mask) for mask in layer["masks"]],
        )
        return result
    fresh = assets.new_layer(layer["id"], layer["name"], layer["type"])
    base = {prop["channel"]: prop for prop in fresh["channels"]}
    effect, defaults = rna_of("OP_TextureEffect"), document.defaults("OP_TextureEffect")
    result["values"] = changed_fields(layer, rna_of("OP_Layer"), fresh)
    result["channels"] = {
        prop["channel"]: dict(
            values=changed_fields(prop, rna_of("OP_Channel"), base[prop["channel"]]),
            effects=[
                dict(
                    id=item["id"],
                    kind=item["kind"],
                    values=changed_fields(item, effect, dict(defaults, kind=item["kind"])),
                )
                for item in prop["effects"]
            ],
        )
        for prop in channels
        if layer["type"] != "FOLDER" or prop["effects"]
    }
    result["masks"] = [mask_view(mask, True) for mask in layer["masks"]]
    return result


def get_material(session, context, args):
    ts = session.target(context)
    current = document.snapshot(ts)
    names = {value: key for key, value in session.aliases.items()}
    if "layer" in args:
        identifier = session.resolve(args["layer"], current)
        layer = commands.find(current["layers"], identifier)
        result = dict(layer=dict(layer_view(layer, True), alias=names.get(identifier)))
        if layer["type"] == "FOLDER":
            controls = controls_view(ts, stack_layer(ts, identifier))
            if controls:
                result["controls"] = controls
                result["use"] = "Change them with edit_stack set {layer, controls: {name: value}}"
        destinations = {identifier, *(m["id"] for m in layer["masks"])}
        result["paths"] = [
            dict(
                stroke=s.id,
                name=s.name,
                destination=session.paths[s.id][0],
                points=len(json.loads(s.path_data)["points"]),
                radius=s.radius,
            )
            for s in ts.id_data.open_painter.strokes
            if s.path_data and s.id in session.paths and session.paths[s.id][0] in destinations
        ]
        return result
    from .scene_tools import texels_per_metre

    density = texels_per_metre(ts, context)
    return dict(
        texture_set=dict(
            id=ts.id,
            name=ts.name,
            resolution=int(ts.resolution),
            **({} if density is None else dict(texels_per_metre=density)),
        ),
        surface={key: round(float(value), 5) for key, value in current["surface"].items()},
        order="bottom to top",
        layers=[
            dict(
                layer_view(layer),
                **(dict(alias=names[layer["id"]]) if layer["id"] in names else {}),
            )
            for layer in current["layers"]
        ],
        aging=dict(active=bool(ts.aging.folder_id), material=ts.aging.material),
    )


KINDS = ("material", "effect", "module")


def library_controls(identifier, detailed=False):
    from ..smart_materials import controls as master

    kind, _, name = identifier.partition(":")
    found = master.CONTROLS.get(name, ()) if kind != "effect" else ()
    if not detailed:
        return [control.label for control in found]
    return [
        dict(
            name=control.label,
            kind=control_kind(control),
            **(dict(description=control.description) if control.description else {}),
        )
        for control in found
    ]


def effect_amount(data):
    """How much of a library effect its mask lets through, when a generator draws that mask.

    A generator answers to that one number. A procedural pattern, a picture or a baked map
    used as the mask does not read it, so such an effect lists none."""
    settings = data["layers"][0].get("mask") or {}
    if any(settings.get(key) for key in ("baked", "procedural", "generated_source")):
        return None
    return settings.get("amount")


def search_library(session, context, args):
    from ..smart_materials.composer import requirements

    records = assets.records()
    if "asset_id" in args:
        if args["asset_id"] not in records:
            raise ToolError(f"No library asset {args['asset_id']}; find one with search_library")
        result = document.encode(assets.describe(args["asset_id"]))
        result.pop("note", None)
        result["controls"] = library_controls(args["asset_id"], True)
        result["use"] = (
            "edit_stack add_asset {id: new:name, asset: this id, parent: a folder, controls: {...}}"
        )
        return result
    words = args.get("query", "").lower().replace("_", " ").split()
    rows = []
    for identifier, data in records.items():
        kind, _, name = identifier.partition(":")
        if args.get("kind", kind) != kind:
            continue
        description = data.get("description") or f"One {name.lower()} layer to put over a material"
        text = f"{identifier} {description} {data.get('category', '')}".lower()
        score = sum(word in text for word in words)
        if words and not score:
            continue
        entry = dict(
            id=identifier,
            category=data.get("category", kind.title() + "s"),
            description=description,
            layers=len(data.get("layers", ())),
            needs_maps=sorted(requirements(data)),
        )
        controls = library_controls(identifier)
        if controls:
            entry["controls"] = controls
        amount = effect_amount(data) if kind == "effect" else None
        if amount is not None:
            entry["amount"] = amount
        rows.append((-score, KINDS.index(kind), identifier, entry))
    rows.sort(key=lambda row: row[:3])
    page = [row[3] for row in rows[: args["limit"]]]
    result = dict(assets=page, total=len(rows))
    if any(entry["id"].startswith("effect:") for entry in page):
        result["effects"] = (
            "An effect is one layer. Where one lists an amount, that is how much of it its mask "
            "lets through: look at the effect after adding it and turn it with edit_stack set "
            "{layer: <its id>, mask: <its mask's name, from get_material>, values: {amount: ...}}: "
            "a thin film of dust is about 0.1. Dirt that still lies thinly over open faces is "
            "confined with the mask's levels: values: {black: 0.3} keeps only its strongest "
            "places. An effect without an amount, such as Rust or Oil, is drawn by patterns: raise "
            "black and white of its masks together by 0.03 to 0.05 for less of it, lower them for "
            "more (the other way round on an inverted mask). The layer's opacity, edit_stack set "
            "{layer: <its id>, values: {opacity: ...}}, thins all of it: right for a film, not for rust."
        )
    if len(page) < len(rows):
        result["note"] = "More match: raise limit (up to 80), add words to query or give a kind."
    found = [] if "kind" in args else pattern_levels.search(words)
    if found:
        result["patterns"] = pattern_levels.catalog(found)
        result["patterns_use"] = (
            "Patterns are no assets: a mask draws one with source PROCEDURAL and procedural: its "
            "name. describe_fields topic catalogs lists them all and explains the numbers."
        )
    return result


def describe_fields(session, context, args):
    from ..core.surface_settings import BOUNDS, DEFAULTS
    from ..generators.base import REQUIRED_MAPS
    from ..texture_engine.filters import CATALOG as FILTERS

    topic = args["topic"]
    if topic == "workflow":
        from .guide import WORKFLOW

        return WORKFLOW
    groups = dict(
        layer="OP_Layer",
        channel="OP_Channel",
        mask="OP_Mask",
        effect="OP_TextureEffect",
        text="OP_TextSettings",
        mesh="OP_MeshSelector",
        influence="OP_Influencer",
        bake="OP_BakeSettings",
        export="OP_ExportSettings",
        aging="OP_Aging",
    )
    if topic in groups:
        result = dict(fields=describe(rna_of(groups[topic])))
        if topic == "aging":
            result["periods"] = describe(rna_of("OP_AgingPeriod"))
            result["events"] = describe(rna_of("OP_AgingEvent"))
        if topic == "text":
            result["fonts"] = sorted(fonts())
        if topic == "mask":
            result["read_by_source"] = mask_sources.described()
        return result
    if topic == "surface":
        return dict(
            fields=[
                f"{key}: {BOUNDS[key][0]} to {BOUNDS[key][1]} = {value}"
                for key, value in DEFAULTS.items()
            ]
        )
    if topic == "operations":
        return dict(operations=OPERATIONS)
    if topic == "commands":
        return dict(
            commands=list(COMMANDS),
            create_surface=[
                "family picks the material: its pattern, color, roughness and relief. The values "
                "left out keep the family's own.",
                "color is linear red, green, blue and alpha, each 0 to 1, not a hex color.",
                "period_m is the real width of one repeat in metres: a growth ring of wood, a "
                "thread pair of cloth, a brush line of metal. height_m is its relief. Both need "
                "the model's real size (configure_texture_set metres_per_unit and size_source).",
                "Grain direction: axis_v runs along the grain, in world directions; axis_u, "
                "across it, follows when it is left out. Without axes WOOD runs along the long "
                "side of every separate part (frame COMPONENT), and the other families follow "
                "each object's own axes (frame OBJECT).",
                "WOOD cuts every part from its own place in the log, so no two boards match. The "
                "channel field material_member_offset sets how far apart, 0 for none.",
            ],
        )
    if topic == "actions":
        actions = {
            name: dict(
                needs=grant,
                fields=describe(getattr(bpy.ops.open_painter, name).get_rna_type()),
            )
            for name, grant in ACTIONS.items()
        }
        actions["module_insert"]["fields"] = ["module: " + " | ".join(library_modules(context))]
        return dict(actions=actions)
    if topic == "stroke":
        from .contract import STROKE

        return dict(stroke=STROKE)
    return dict(
        procedurals=pattern_levels.catalog(),
        procedural_levels=pattern_levels.LEGEND,
        filters=FILTERS,
        generators={key: sorted(maps) for key, maps in REQUIRED_MAPS.items()},
        generators_use=mask_sources.GENERATORS,
        channels=list(CHANNELS),
    )


# ---- committing -------------------------------------------------------------------------


def off_limits(session, ts, before):
    """What an assistant may not change: every lock with all that lies inside it, and the painting
    that is the artist's, because this session did not make it or the artist worked on it since."""
    return commands.protected(ts, before, session.made)


def layers_of(held):
    """The layers that are ``held`` as a whole."""
    return {path[1] for path in held if len(path) == 2}


def guard(ts, held, before, after):
    """Refuse a change to what is ``held`` (``off_limits``) and to the way it shows, or anything
    new in a locked folder."""
    held = {*held, *commands.locked(ts, after)}
    whole = layers_of(held)
    before_after = (
        [x["id"] for x in side["layers"] if x["id"] in whole] for side in (before, after)
    )
    changes = document.changes(before, after)
    if (
        len(set(map(tuple, before_after))) > 1
        or any(
            path[:length] in held for path, _, _ in changes for length in range(1, len(path) + 1)
        )
        or repainted(before, changes)
    ):
        raise ToolError(
            "That would change content the artist painted or locked. Work on another layer."
        )
    if why := commands.disturbed(before, after, held, changes):
        raise ToolError(why)


def repainted(before, changes):
    """Whether ``changes`` drop the picture of a decal that somebody has painted on."""
    dropped = {
        (path[1], path[3])
        for path, _, _ in changes
        if len(path) == 5 and path[::2] == ("layers", "channels", "image")
    }
    return bool(dropped) and artwork.painted_on(
        prop["image"]
        for layer in before["layers"]
        for prop in layer["channels"]
        if (layer["id"], prop["channel"]) in dropped
    )


def pieces(document):
    """The ids of a document's layers and masks."""
    return {
        item["id"]
        for layer in document["layers"]
        for item in (layer, *layer["masks"])
        if item["id"]
    }


def commit(session, ts, before, after, summary):
    """Apply a whole document or none of it."""
    from ..evaluation import cache
    from ..evaluation.shader_preview import authoring_batch

    transactions.available(ts)
    commands.validate_document(ts, before, after)
    guard(ts, off_limits(session, ts, before), before, after)
    with authoring_batch(ts):
        try:
            document.apply(ts, after)
        except Exception:
            document.apply(ts, before)
            raise
    session.remember(ts, summary, before)
    cache.wake()
    return document.report(before, document.snapshot(ts))


def describe_error(error, index, op):
    text = str(error)
    return ToolError(
        text if text.startswith("operations[") else f"operations[{index}] ({op}): {text}"
    )


class Edit:
    """One batch of operations on a detached document."""

    def __init__(self, session, ts):
        self.session, self.ts = session, ts
        self.before = document.snapshot(ts)
        self.held = layers_of(off_limits(session, ts, self.before))
        self.after = document.clone(self.before)
        self.layers = self.after["layers"]
        self.aliases = {}
        self.made = set()
        self.touched = False
        self.notes = []
        self.sized = set()  # (layer id, channel or mask id) of the patterns written here

    def live(self, action):
        """Run ``action`` on the texture set itself, between the document edits around it.

        A smart material is built by the code behind the artist's own button, and its master
        controls write real properties. The batch so far is applied first and read back
        afterwards. If anything later fails, edit_stack restores the stack as it was.
        """
        commands.validate_document(self.ts, self.before, self.after)
        self.touched = True
        document.apply(self.ts, self.after)
        result = action()
        self.after = document.snapshot(self.ts)
        self.layers = self.after["layers"]
        return result

    # identity
    def claim(self, alias):
        """Refuse an id that already names something, or that is no id for a new item."""
        if alias in self.aliases or (
            alias in self.session.aliases and alias in self.session.living(self.after)
        ):
            raise ToolError(f"{alias} is already used; choose another id")
        if not alias.startswith("new:"):
            raise ToolError("New items need an id that starts with new:")

    def allocate(self, alias):
        self.claim(alias)
        identifier = self.aliases[alias] = new_id()
        self.made.add(identifier)
        return identifier

    def id(self, name):
        return self.aliases.get(name) or self.session.resolve(name, self.after)

    def layer(self, name):
        return commands.find(self.layers, self.id(name))

    def item(self, records, name, what):
        wanted = self.aliases.get(name) or self.session.aliases.get(name, name)
        for record in records:
            if record.get("id") == wanted:
                return record
        named = [record for record in records if record.get("name") == name]
        if len(named) != 1:
            raise ToolError(f"No {what} {name} on this layer")
        return named[0]

    def channel(self, layer, name):
        return commands.find(layer["channels"], name, "channel")

    def refer(self, record, values, path):
        """Let a field that reads another layer name it: by its id, its name or a new: id.

        An anchor is what a layer publishes, so the layer named there publishes its result."""
        given = values.get("reference_mask")
        if given:
            record["reference_mask"] = self.aliases.get(given) or self.session.aliases.get(
                given, given
            )
        given = values.get("reference_layer")
        if given:
            record["reference_layer"] = self.layer(given)["id"]
        for field in ANCHORS & values.keys():
            given = values[field]
            if not given or any(anchor == given for anchor in self.anchored()):
                continue
            ending = next((end for end in (OUTPUT_SUFFIX, GROUP_SUFFIX) if given.endswith(end)), "")
            try:
                found = self.id(given.removesuffix(ending))
                layer = next((item for item in self.layers if item["id"] == found), None)
            except ToolError as error:
                raise ToolError(f"{path}.{field}: {error}") from None
            if layer is None:  # an anchor mask or filter of this session
                record[field] = found
                continue
            record[field] = found + (ending or OUTPUT_SUFFIX)
            layer["publish_group" if ending == GROUP_SUFFIX else "publish_output"] = True

    def anchored(self):
        """The ids of the anchor masks and filters in the stack."""
        for layer in self.layers:
            yield from (mask["id"] for mask in layer["masks"] if mask["source"] == "ANCHOR")
            for prop in layer["channels"]:
                yield from (item["id"] for item in prop["effects"] if item["kind"] == "ANCHOR")

    # order: stored bottom first, a folder's content next to its folder
    def subtree(self, identifier):
        return commands.scope_ids(self.after, identifier)

    def place(self, records, parent="", below=None, above=None):
        """Insert a layer and its content beside another, or on top of the folder."""
        if below and above:
            raise ToolError("Use below or above, not both")
        beside = below or above
        if beside:
            anchor = self.layer(beside)
            records[0]["parent_id"] = anchor["parent_id"]
            group = self.subtree(anchor["id"])
            spots = [i for i, layer in enumerate(self.layers) if layer["id"] in group]
            index = min(spots) if below else max(spots) + 1
        else:
            if parent:
                folder = self.layer(parent)
                if folder["type"] != "FOLDER":
                    raise ToolError(f"{folder['name']} is not a folder")
                parent = folder["id"]
                group = self.subtree(parent)
                index = max(i for i, x in enumerate(self.layers) if x["id"] in group) + 1
            else:
                index = len(self.layers)
            records[0]["parent_id"] = parent
        self.layers[index:index] = records

    # operations
    def add_layer(self, op):
        layer = assets.new_layer(self.allocate(op["id"]), op["name"], op.get("kind", "FILL"))
        if "channels" in op:
            self.channels(layer, op["channels"])
        merge(layer, rna_of("OP_Layer"), op.get("values", {}), "values")
        self.place([layer], op.get("parent", ""), op.get("below"), op.get("above"))

    def add_baked(self, op):
        """The baked normal and occlusion as a fill layer: the stack's bottom unless placed."""
        baked = baked_shown(self.ts)
        wanted = op.get("maps") or list(baked)
        if not wanted or any(kind not in baked for kind in wanted):
            raise ToolError(
                "Nothing to show yet: bake AO, or NORMAL from high-poly sources, with bake_maps"
            )
        for layer in self.layers:
            for prop in layer["channels"]:
                kind = prop["channel"]
                if (
                    kind in wanted
                    and prop["enabled"]
                    and image_name(prop.get("image")) == baked[kind].name
                ):
                    raise ToolError(f"{layer['name']} already shows the baked {kind}")
        layer = assets.new_layer(self.allocate(op["id"]), op.get("name", "Baked mesh maps"), "FILL")
        self.channels(
            layer,
            {kind: dict(image=baked[kind].name, blend_mode=BAKED_BLEND[kind]) for kind in wanted},
        )
        if any(key in op for key in ("parent", "below", "above")):
            self.place([layer], op.get("parent", ""), op.get("below"), op.get("above"))
        else:
            self.layers.insert(0, layer)

    def add_model_maps(self, op):
        """The maps the model's own materials brought: a fill layer, or one for each material."""
        from . import model_maps

        wanted = op.get("maps") or ["NORMAL"]
        materials = model_maps.of_set(self.ts)
        parts = [
            (material, {channel: found[channel] for channel in wanted if channel in found})
            for material, found, _, _ in materials
        ]
        parts = [
            (material, maps) for material, maps in parts if any(m.image for m in maps.values())
        ]
        lost = sorted(
            f"{channel} of {material.name} comes out of its node {node}, which changes the image"
            for material, _, nodes, _ in materials
            for channel, node in nodes.items()
            if channel in wanted
        )
        moved = sorted(
            {channel for *_, elsewhere in materials for channel in elsewhere if channel in wanted}
        )
        if moved:
            lost.append(
                f"{', '.join(moved)}: laid out on another UV map than the set reads now, so it "
                "no longer fits. It does before configure_texture_set packs or unwraps the meshes"
            )
        if not parts:
            raise ToolError(
                f"The model's own materials bring no {' or '.join(wanted)} image to keep"
                + "".join(f". {reason}" for reason in lost)
            )
        name = op.get("name", "The model's own maps")
        records = []
        if len(parts) > 1:
            records.append(assets.new_layer(self.allocate(op["id"]), name, "FOLDER"))
        for number, (material, maps) in enumerate(parts, 1):
            alias = op["id"] if len(parts) == 1 else f"{op['id']}_{number}"
            layer = assets.new_layer(
                self.allocate(alias), name if len(parts) == 1 else material.name, "FILL"
            )
            self.channels(layer, {c: model_maps.fields(c, item) for c, item in maps.items()})
            if len(parts) > 1:
                layer["parent_id"] = records[0]["id"]
            records.append(layer)
        placed = any(op.get(key) for key in ("parent", "below", "above"))
        if placed:
            self.place(records, op.get("parent", ""), op.get("below"), op.get("above"))
        else:
            self.layers[0:0] = records
        # A material that covers a part of the set brings maps for that part alone.
        if len({ref.original_material for ref in self.ts.assignments if ref.object}) > 1:
            for number, (material, _) in enumerate(parts, 1):
                alias = op["id"] if len(parts) == 1 else f"{op['id']}_{number}"
                self.add_mask(
                    dict(
                        id=f"{alias}_faces",
                        layer=alias,
                        name=material.name,
                        values=dict(
                            source="MESH", mesh=dict(kind="MATERIAL", material=material.name)
                        ),
                    )
                )
        if any("NORMAL" in maps for _, maps in parts):
            records[0]["publish_output"] = True
            self.notes.append(
                f"Wear and dirt follow the relief of {name} once their mask names it: "
                f"detail_normal_anchor: {op['id']} on a GENERATOR mask such as WORN_EDGES, "
                "CAVITY_DIRT, DIRT or RUST."
            )
        self.notes += [f"Not kept. {reason}." for reason in lost]

    def add_asset(self, op):
        """A library smart material, effect or module, built as the artist's own button builds it."""
        from ..core import layer_stack as stack
        from ..smart_materials import composer

        kind, _, name = op["asset"].partition(":")
        table = dict(
            material=composer.CATALOG, effect=composer.EFFECTS, module=composer.MODULES
        ).get(kind)
        if table is None or name not in table:
            raise ToolError(f"No library asset {op['asset']}; find one with search_library")
        if kind == "effect" and "controls" in op:
            raise ToolError(
                "controls: a single effect has none. Turn it after adding it: its mask's amount "
                "where search_library lists one (edit_stack set {layer, mask, values: {amount}}), "
                "otherwise its layer's opacity."
            )
        alias = op["id"]
        self.claim(alias)
        # Where it goes is settled before the set is touched.
        if op.get("below") and op.get("above"):
            raise ToolError("Use below or above, not both")
        for key in ("parent", "below", "above"):
            if op.get(key) and self.layer(op[key])["type"] != "FOLDER" and key == "parent":
                raise ToolError(f"{self.layer(op[key])['name']} is not a folder")
        data, seed = table[name], op.get("seed", 1)
        surface = kind == "material" and op.get("surface", not self.layers)
        known = {layer["id"] for layer in self.layers}
        finer, turn = op.get("scale", 1.0), op.get("turn", 0.0)
        if type(finer) not in (int, float) or not 0.01 <= finer <= 100:
            raise ToolError("scale: expected a number from 0.01 to 100")
        if type(turn) not in (int, float) or not -360 <= turn <= 360:
            raise ToolError("turn: expected degrees from -360 to 360")

        def build():
            from .scene_tools import RELIEF, fit

            ts = self.ts
            ts.active_layer = max(0, len(ts.layers) - 1)
            before = {layer.id for layer in ts.layers}
            try:
                if kind == "effect":
                    composer.preflight(ts, data, name)
                    root = composer._fill(ts, data, "", composer._seed(name, 0, seed)).id
                    stack.invalidate(ts)
                else:
                    root = composer.apply_document(
                        ts, data, name, seed, parent_id="", surface=surface
                    ).id
            except composer.MissingMeshMaps as error:
                raise ToolError(
                    f"{op['asset']} needs the mesh maps {', '.join(error.missing)}. "
                    "Bake them with bake_maps, then add it again."
                ) from None
            model, fresh = fit(ts), {layer.id for layer in ts.layers} - before
            fit_patterns(ts, fresh, model * finer, float(finer))
            if turn:
                turn_patterns(ts, fresh, math.radians(turn))
            if surface:
                # The recipe's own relief depth, drawn for the design size like its patterns.
                # A set that already held the drawn depth is fitted as well: the recipe writes
                # nothing then, so a change of the value says nothing about whose it is.
                drawn = data.get("surface", {}).get("height_distance", RELIEF)
                if not math.isclose(ts.height_distance, drawn / model, rel_tol=1e-6, abs_tol=1e-9):
                    ts.height_distance = drawn / model
            if "controls" in op:
                set_controls(ts, stack_layer(ts, root), op["controls"])
            return root

        root = self.live(build)
        records = [layer for layer in self.layers if layer["id"] not in known]
        records.sort(key=lambda item: item["id"] != root)
        self.aliases[alias] = root
        for item in records:
            self.made.add(item["id"])
            self.made.update(mask["id"] for mask in item["masks"] if mask.get("id"))
            self.made.update(e["id"] for p in item["channels"] for e in p["effects"] if e.get("id"))
        if "name" in op:
            records[0]["name"] = op["name"]
        if any(op.get(key) for key in ("parent", "below", "above")):
            self.layers[:] = [layer for layer in self.layers if layer["id"] in known]
            self.place(records, op.get("parent", ""), op.get("below"), op.get("above"))

    def size(self, layer, owner, values):
        """Remember an owner whose pattern these values may have resized."""
        if type(values) is dict and SIZING & values.keys():
            self.sized.add((layer["id"], owner.get("channel") or owner["id"]))

    def channels(self, layer, values):
        if type(values) is not dict or set(values) - set(CHANNELS):
            raise ToolError(f"channels: use {', '.join(CHANNELS)}")
        for prop in layer["channels"]:
            if layer["type"] == "FILL":
                prop["enabled"] = prop["channel"] in values
            if prop["channel"] in values:
                self.fill(prop, values[prop["channel"]], f"channels.{prop['channel']}")
                self.size(layer, prop, values[prop["channel"]])

    def fill(self, prop, values, path):
        """A plain number or hex color is the channel's value."""
        if type(values) in (int, float):
            values = dict(value=values)
        elif type(values) is str:
            values = dict(color=values)
        merge(prop, rna_of("OP_Channel"), values, path)
        self.refer(prop, values, path)
        if "value" in values and "color" not in values:
            prop["color"] = [prop["value"]] * 3 + [1.0]

    def add_decal(self, op):
        identifier = self.allocate(op["id"])
        layer = assets.new_layer(identifier, op["name"])
        frame = op["frame"]
        u, v = (np.asarray(frame[key], np.float64) for key in ("axis_u", "axis_v"))
        if not np.linalg.norm(u) or not np.linalg.norm(np.cross(u, v)):
            raise ToolError("frame: axis_u and axis_v must point in different directions")
        u = u / np.linalg.norm(u)
        v = v - u * (v @ u)
        v = v / np.linalg.norm(v)
        extent = [float(side) for side in frame["extent"]]
        if min(extent) <= 0:
            raise ToolError("frame.extent: both sides must be above zero")
        layer.update(
            decal_inline=True,
            decal_origin=[float(x) for x in frame["origin"]],
            decal_extent=extent,
            decal_axes=[float(x) for x in (*u, *v, *np.cross(u, v))],
            decal_depth=float(frame.get("depth", max(extent) * 0.1)),
            decal_falloff=float(frame.get("softness", 0.0)),
            decal_facing=True,
        )
        spread = density(
            self.ts, layer["decal_origin"], (u, v, np.cross(u, v)), extent, layer["decal_depth"]
        )
        given = op.get("pixels")
        pixels, soft = (
            (given, False) if given else artwork.fitting(extent, spread, int(self.ts.resolution))
        )
        art = artwork.rasterize(op["art"], extent, pixels, soft)
        letters = [item.get("size", 0.3) for item in op["art"] if "text" in item]
        if letters:
            self.lettering(op["name"], min(letters) * extent[1] * spread**0.5)
        for prop in layer["channels"]:
            key = prop["channel"]
            value = op.get("glow" if key == "EMISSION" else key.lower())
            prop["enabled"] = key == "BASE_COLOR" or value is not None
            if not prop["enabled"]:
                continue
            prop["image"] = art_image(
                f"{op['name']} {key.title()}",
                artwork.shaded(art, key, value),
                key in {"BASE_COLOR", "EMISSION"},
            )
            if not given:
                artwork.remember(prop["image"], op["art"], extent, spread, soft, key, value)
            prop["projection"] = "DECAL"
        merge(layer, rna_of("OP_Layer"), op.get("values", {}), "values")
        self.place([layer], op.get("parent", ""), op.get("below"), op.get("above"))

    def lettering(self, name, tall):
        """Note a decal whose smallest capitals are too few texels to read on the model.

        ``tall`` is their height as a share of the texture's side. A picture taken from a
        distance does not show it: the lettering only looks soft there.
        """
        size = int(self.ts.resolution)
        texels = tall * size
        if not tall or texels >= LEGIBLE:
            return
        enough = next((n for n in SIZES if n > size and tall * n >= LEGIBLE), None)
        count = (
            f"{texels:.0f} texels"
            if texels >= 1.5
            else "about one texel"
            if texels >= 0.5
            else "less than one texel"
        )
        remedy = (
            f"Make it larger, or raise the set's resolution: it reads at {enough}."
            if enough
            else "Make it larger: no resolution of the set would let it read."
        )
        self.notes.append(
            f"{name}: its smallest lettering is {count} tall at {size} px, and a capital "
            f"needs about {LEGIBLE} to read. {remedy}"
        )

    def add_mask(self, op):
        layer = self.layer(op["layer"])
        values = dict(op["values"])
        source = values.pop("source", None)
        if source is None:
            raise ToolError("values.source: say what the mask reads")
        if source in {"PAINT", "STROKES"}:
            raise ToolError("Paint a mask with paint_strokes and mask_layer")
        mask = document.defaults("OP_Mask")
        rna = rna_of("OP_Mask")
        mask["source"] = convert(rna.properties["source"], source, "values.source")
        mask_sources.check(source, values)
        mask["id"] = self.allocate(op["id"])
        mask["name"] = op.get("name", source.title())
        # A scene field updates by itself here: nobody is there to press Update.
        mask["influence"]["mode"] = "LIVE"
        merge(mask, rna, values, "values")
        self.refer(mask, values, "values")
        if "group" in op:
            mask["parent_id"] = self.item(layer["masks"], op["group"], "mask group")["id"]
        self.masks(mask)
        layer["masks"].append(mask)
        if source in {"PROCEDURAL", "NOISE"}:
            self.sized.add((layer["id"], mask["id"]))

    def masks(self, mask):
        if mask["source"] == "GENERATOR" and mask["generator"] == "AGE":
            from ..aging import engine

            if not engine.folder_of(self.ts):
                raise ToolError("Apply age_material first so the mask has a simulation to follow")
            mask["age_value"] = engine.prediction(self.ts)["state"].outcomes()[mask["age_signal"]]
        if mask["source"] == "MESH" and mask["mesh"]["kind"] == "ATTRIBUTE":
            name = mask["mesh"]["attribute"]
            if not any(
                ref.object and name in ref.object.data.attributes for ref in self.ts.assignments
            ):
                raise ToolError(f"No assigned mesh has the attribute {name}; use tag_parts first")

    def add_effect(self, op):
        from ..texture_engine.filters import CATALOG

        if op["kind"] not in CATALOG:
            raise ToolError(f"Unknown filter {op['kind']}; see describe_fields topic 'catalogs'")
        effect = document.defaults("OP_TextureEffect")
        effect.update(id=self.allocate(op["id"]), kind=op["kind"], name=op["kind"].title())
        merge(effect, rna_of("OP_TextureEffect"), op.get("values", {}), "values", {"kind"})
        self.channel(self.layer(op["layer"]), op["channel"])["effects"].append(effect)

    def set(self, op):
        layer = self.layer(op["layer"])
        if "controls" in op:
            if op.keys() & {"mask", "effect", "channel"}:
                raise ToolError("controls belong to the smart material folder, not a part of it")
            identifier = layer["id"]
            self.live(
                lambda: set_controls(self.ts, stack_layer(self.ts, identifier), op["controls"])
            )
            if "values" not in op:
                return
            layer = self.layer(op["layer"])
        elif "values" not in op:
            raise ToolError("Give values, or controls for a smart material folder")
        if "mask" in op:
            mask = self.item(layer["masks"], op["mask"], "mask")
            source, values = mask["source"], dict(op["values"])
            if values.pop("source", source) != source:
                raise ToolError(
                    f"values.source: this mask reads {source}, and a mask keeps its source. "
                    "Remove it and add a mask with the other source"
                )
            mask_sources.check(source, values)
            merge(mask, rna_of("OP_Mask"), values, "values")
            self.refer(mask, values, "values")
            self.masks(mask)
            self.size(layer, mask, values)
        elif "effect" in op:
            if "channel" not in op:
                raise ToolError("Name the effect's channel")
            effects = self.channel(layer, op["channel"])["effects"]
            effect = self.item(effects, op["effect"], "filter")
            merge(effect, rna_of("OP_TextureEffect"), op["values"], "values", {"kind"})
        elif "channel" in op:
            prop = self.channel(layer, op["channel"])
            if layer["type"] == "FILL" and "enabled" not in op["values"]:
                prop["enabled"] = True
            self.fill(prop, op["values"], "values")
            self.size(layer, prop, op["values"])
        else:
            merge(layer, rna_of("OP_Layer"), op["values"], "values")

    def move(self, op):
        layer = self.layer(op["layer"])
        group = self.subtree(layer["id"])
        if fixed := next((item for item in self.layers if item["id"] in group & self.held), None):
            raise ToolError(
                f"{fixed['name']} is painted or locked by the artist and keeps its place in the "
                "stack. Move your own layers above or below it instead."
            )
        for key in ("parent", "below", "above"):
            if op.get(key) and self.id(op[key]) in group:
                raise ToolError("A layer cannot move into or beside itself")
        records = [item for item in self.layers if item["id"] in group]
        # The moved layer leads, whatever order its folder kept it in.
        records.sort(key=lambda item: item["id"] != layer["id"])
        self.layers[:] = [item for item in self.layers if item["id"] not in group]
        self.place(records, op.get("parent", layer["parent_id"]), op.get("below"), op.get("above"))

    def duplicate(self, op):
        source = self.layer(op["layer"])
        group = self.subtree(source["id"])
        records = document.clone([item for item in self.layers if item["id"] in group])
        records.sort(key=lambda item: item["id"] != source["id"])
        if any(item["type"] == "PAINT" for item in records) or any(
            mask["source"] in {"PAINT", "STROKES"} for item in records for mask in item["masks"]
        ):
            raise ToolError("Painted layers and masks cannot be duplicated here")
        fresh = {source["id"]: self.allocate(op["id"])}
        for item in records:
            fresh.setdefault(item["id"], new_id())
            for record in (*item["masks"], *(e for p in item["channels"] for e in p["effects"])):
                if record.get("id"):
                    fresh[record["id"]] = new_id()
        self.made.update(fresh.values())

        def renew(value):
            if isinstance(value, dict):
                return {key: renew(item) for key, item in value.items()}
            if isinstance(value, list):
                return [renew(item) for item in value]
            return fresh.get(value, value) if type(value) is str else value

        records = renew(records)
        records[0]["name"] = op.get("name", source["name"] + " copy")
        self.place(records, above=source["id"])

    def remove(self, op):
        layer = self.layer(op["layer"])
        if "mask" in op:
            mask = self.item(layer["masks"], op["mask"], "mask")
            doomed = {mask["id"]}
            while True:
                more = {m["id"] for m in layer["masks"] if m["parent_id"] in doomed} - doomed
                if not more:
                    break
                doomed |= more
            layer["masks"][:] = [m for m in layer["masks"] if m["id"] not in doomed]
        elif "effect" in op:
            if "channel" not in op:
                raise ToolError("Name the effect's channel")
            effects = self.channel(layer, op["channel"])["effects"]
            effects.remove(self.item(effects, op["effect"], "filter"))
        elif "channel" in op:
            raise ToolError("Set the channel's enabled field to false instead")
        else:
            doomed = self.subtree(layer["id"])
            self.layers[:] = [item for item in self.layers if item["id"] not in doomed]

    def set_surface(self, op):
        from ..core.surface_settings import valid

        for key, value in op["values"].items():
            if not valid(key, value):
                raise ToolError(f"values.{key}: see describe_fields topic 'surface'")
            self.after["surface"][key] = float(value)


def art_image(name, pixels, is_color):
    from ..constants import OWNER
    from ..core import image_manager

    height, width = pixels.shape[:2]
    image = bpy.data.images.new(name, width=width, height=height, alpha=True, float_buffer=True)
    image[OWNER] = True
    image.colorspace_settings.name = "Linear Rec.709" if is_color else "Non-Color"
    image_manager.adopt_alpha_mode(image)
    image.use_fake_user = True
    image_manager.write(image, pixels)
    return image


def edit_stack(session, context, args):
    from ..evaluation.shader_preview import authoring_batch

    ts = session.target(context)
    transactions.available(ts)
    resources = transactions.resources()
    edit = None
    try:
        with authoring_batch(ts):
            edit = Edit(session, ts)
            for index, raw in enumerate(args["operations"]):
                try:
                    op = check(raw, OPERATIONS[raw["op"]], f"operations[{index}]")
                    getattr(edit, op["op"])(op)
                except (ToolError, schema.AuthoringError, ValueError) as error:
                    raise describe_error(error, index, raw["op"]) from None
            see_through = image_alpha.settle(ts, edit.before, edit.after)
            if see_through:
                edit.notes.append(
                    f"{', '.join(see_through)}: the image is see-through on this model, so its alpha now "
                    "sets Opacity (image_alpha OPACITY). Use COVERAGE to show the layers below instead."
                )
            session.made |= edit.made
            try:
                changes = commit(session, ts, edit.before, edit.after, args["summary"])
            except Exception:
                session.made -= edit.made
                raise
    except Exception:
        if edit is not None and edit.touched:
            # A smart material or a master control was already on the set: put all of it back.
            with authoring_batch(ts):
                document.apply(ts, edit.before)
        transactions.discard_new(resources)
        raise
    session.aliases.update(edit.aliases)
    sizes = pattern_sizes(ts, edit.sized)
    return dict(
        status="Applied",
        summary=args["summary"],
        layers=len(ts.layers),
        new=sorted(edit.aliases),
        changes=changes[:40],
        **(dict(patterns=sizes) if sizes else {}),
        **(dict(notes=edit.notes) if edit.notes else {}),
    )


def author_material(session, context, args):
    ts = session.target(context)
    allowed = {spec["properties"]["op"]["enum"][0] for spec in COMMANDS}
    before = document.snapshot(ts)
    scoped = session.living(before)

    def known(value):
        """Aliases from earlier calls stand for their IDs."""
        if isinstance(value, dict):
            return {key: known(item) for key, item in value.items()}
        if isinstance(value, list):
            return [known(item) for item in value]
        return scoped.get(value, value) if type(value) is str else value

    work = []
    for index, command in enumerate(args["commands"]):
        if command["op"] == "insert_asset":
            raise ToolError(
                f"commands[{index}]: library materials are added with edit_stack, operation "
                "add_asset {id, asset, parent, controls}. It builds them as the artist's own "
                "button does and gives them master controls."
            )
        if command["op"] not in allowed:
            raise ToolError(f"commands[{index}]: use one of {', '.join(sorted(allowed))}")
        if command.get("id") in scoped:
            raise ToolError(f"commands[{index}]: {command['id']} is already used")
        placed = command.get("values")
        if (
            command["op"] == "create_surface"
            and isinstance(placed, dict)
            and placed.get("frame", "WORLD") != "WORLD"
            and placed.keys() & {"axis_u", "axis_v", "origin"}
        ):
            raise ToolError(
                f"commands[{index}]: axis_u, axis_v and origin are world directions and places: "
                "use them with frame WORLD. An OBJECT frame follows each object's own axes, a "
                "COMPONENT frame the long side of each part."
            )
        work.append(known(command))
    scope = session.resolve(args["scope"], before) if "scope" in args else ""
    proposal = dict(version=schema.VERSION, summary=args["summary"], commands=work)
    try:
        receipt = transactions.apply(
            ts,
            proposal,
            operation_id="mcp." + new_id(),
            expected_digest=document.digest(ts),
            scope=scope,
            objects={obj.name: obj for obj in context.scene.objects if obj.type == "MESH"},
            # The engine gives every layer unit its own samplers: no per-material texture budget.
            budget=False,
            own=session.made,
        )
    except schema.SizeUnknown:
        raise ToolError(
            "Sizes in metres, object or part frames and grain axes need the model's real size. "
            "Declare it with configure_texture_set {metres_per_unit, size_source}, then send "
            "these commands again."
        ) from None
    session.aliases.update(receipt["aliases"])
    old = {layer["id"] for layer in before["layers"]}
    session.made |= {layer.id for layer in ts.layers if layer.id not in old}
    session.remember(ts, args["summary"], before)
    result = dict(
        status="Applied",
        summary=args["summary"],
        layers=len(ts.layers),
        new=sorted(receipt["aliases"]),
        changes=receipt["changes"][:40],
    )
    if sizes := pattern_sizes(ts, resized(before, document.snapshot(ts))):
        result["patterns"] = sizes
    return result


def undo_change(session, context, args):
    from ..aging import engine

    ts = session.target(context)
    change = next((c for c in reversed(session.changes) if c["set"] == ts.id), None)
    if change is None:
        raise ToolError("This session has no change to undo on this texture set")
    if (
        document.canonical(document.snapshot(ts)) != change.get("after")
        or stroke_state(ts) != change.get("marks")
        or ts.director_locks != change.get("locks")
        or engine.export_settings(ts.aging) != change.get("aging_after")
    ):
        raise ToolError("The stack changed since then. Undo it in Blender instead.")
    transactions.available(ts)
    now = document.snapshot(ts)
    guard(ts, off_limits(session, ts, now), now, change["before"])
    from ..evaluation import cache
    from ..evaluation.shader_preview import authoring_batch

    with authoring_batch(ts):
        if aging := change.get("aging"):
            engine.import_settings(ts.aging, aging, aging["folder_id"])
        document.apply(ts, change["before"])
        if saved := change.get("edited"):
            from ..core import layer_stack
            from ..painting.strokes import touch

            project = ts.id_data.open_painter
            stroke = next(s for s in project.strokes if s.id == saved["id"])
            with layer_stack.replay(ts):
                layer_stack.restore(saved, stroke)
            touch(project, stroke)
            session.paths[stroke.id] = (session.paths[stroke.id][0], content(stroke))
    if change["strokes"]:
        project = ts.id_data.open_painter
        for index in reversed(range(len(project.strokes))):
            if project.strokes[index].id in change["strokes"]:
                session.paths.pop(project.strokes[index].id, None)
                project.strokes.remove(index)
        project.stroke_serial += 1
        from ..core.layer_stack import invalidate

        invalidate(ts)
    session.changes.remove(change)
    session.mark(ts)
    cache.wake()
    return dict(status="Undone", summary=change["summary"], layers=len(ts.layers))


# ---- painting ---------------------------------------------------------------------------


# A capital shorter than this many texels does not read on the model, and the resolutions a set
# can have.
LEGIBLE = 8
SIZES = (512, 1024, 2048, 4096, 8192)


def density(ts, origin, axes, extent, depth):
    """UV area per unit of surface under a decal; 0 when the set's meshes have none to measure.

    Small printed parts often have denser UVs than the panels around them, so the faces the
    decal lands on decide: the densest of them, or the set as a whole when it lands on none.
    """
    from ..geometry.snapshots import targets

    covered = surface = best = 0.0
    half = np.asarray([extent[0] / 2, extent[1] / 2, depth], np.float64)
    with targets(ts) as found:
        for target in found:
            a, b, c = np.moveaxis(target["uv"][target["tri_loops"]].astype(np.float64), 1, 0)
            (bx, by), (cx, cy) = (b - a).T, (c - a).T
            texture = np.abs(bx * cy - by * cx) / 2
            corners = target["positions"][target["tri_vertices"]]
            crossed = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
            area = np.linalg.norm(crossed, axis=1) / 2
            covered, surface = covered + float(texture.sum()), surface + float(area.sum())
            placed = (corners - origin) @ np.asarray(axes).T
            touched = np.all(placed.min(axis=1) <= half, axis=1)
            touched &= np.all(placed.max(axis=1) >= -half, axis=1)
            # Facing the decal, and not a screw or a trim beside it.
            touched &= crossed @ np.asarray(axes[2]) > 0.5 * area
            touched &= area > 0.02 * extent[0] * extent[1]
            if touched.any():
                best = max(best, float((texture[touched] / area[touched]).max()))
    if not best:
        best = covered / surface if covered > 0 and surface > 0 else 0.0
    return best


def walk(stroke, nearest, rng):
    """Evenly spaced samples along a stroke, each on the surface, with their anchors."""
    from mathutils import Vector

    radius = float(stroke["radius"])
    step = max(1e-5, radius * stroke.get("spacing", 0.25))
    points = [(Vector(p[:3]), float(p[3]) if len(p) > 3 else 1.0) for p in stroke["points"]]
    path = [points[0]]
    for (a, pa), (b, pb) in zip(points, points[1:]):
        count = max(1, int(np.ceil((b - a).length / step)))
        if count + len(path) > 20000:
            raise ToolError("The stroke is too long for its radius and spacing")
        path += [(a.lerp(b, i / count), pa + (pb - pa) * i / count) for i in range(1, count + 1)]
    samples, anchors = [], []
    last = None
    for point, pressure in path:
        amount = stroke.get("jitter", 0.0) * radius
        if amount:
            point = point + Vector(rng.uniform(-amount, amount, 3).tolist())
        found = nearest(point)
        if found is None or pressure <= 0:
            continue
        at, normal, polygon, distance = found
        if distance > max(radius * 4, step * 4):
            raise ToolError(
                f"A point at {[round(v, 3) for v in point]} is {distance:.3f} away from the surface"
            )
        tangent = (at - last) if last is not None else normal.orthogonal()
        tangent = tangent - normal * tangent.dot(normal)
        tangent = tangent.normalized() if tangent.length > 1e-9 else normal.orthogonal()
        samples.append([*at, *normal, 1.0, radius * pressure, 0.0, 0.0, *tangent])
        anchors.append([*at, float(polygon)])
        last = at
    if not samples:
        raise ToolError("The stroke does not touch the model")
    return samples, anchors


def unlocked(ts, before, layer, mask=None):
    if layer is None:
        raise ToolError("The destination no longer exists on this set")
    for lock in commands.locks(ts):
        if not lock or lock[0] != "layers":
            continue
        if len(lock) == 1 or (len(lock) == 2 and layer.id in commands.scope_ids(before, lock[1])):
            raise ToolError("The artist locked this layer or folder")
        if lock[1] == layer.id and (not mask or len(lock) < 4 or lock[3] == mask):
            raise ToolError("The artist locked this destination")


def edit_path(session, context, args):
    from ..core import layer_stack

    ts = session.target(context)
    transactions.available(ts)
    project = ts.id_data.open_painter
    identifier = args["stroke"]
    stroke = next((s for s in project.strokes if s.id == identifier), None)
    if identifier not in session.paths or not stroke or stroke.scope != ts.id:
        raise ToolError("Select a path an assistant painted on the current set")
    destination, authored = session.paths[identifier]
    if content(stroke) != authored:
        raise ToolError("The artist changed this path. Work on a new path.")
    before = document.snapshot(ts)
    owners = [(layer, None) for layer in ts.layers if layer.stroke_key == stroke.layer_key]
    owners += [
        (layer, m.id)
        for layer in ts.layers
        for m in layer.masks
        if m.stroke_key == stroke.layer_key
    ]
    if len(owners) != 1 or (owners[0][1] or owners[0][0].id) != destination:
        raise ToolError("The path destination has changed or is shared. Work on a new path.")
    unlocked(ts, before, *owners[0])
    definition = {**json.loads(stroke.path_data), **args["changes"]}
    radius = definition.pop("radius", stroke.radius)
    saved = layer_stack.snapshot(stroke)
    saved.pop("revision")
    length = surface_path.rebuild(stroke, ts, definition, radius)
    sign(stroke)
    session.paths[identifier] = (destination, content(stroke))
    session.remember(ts, "Edited surface path", before, edited=saved)
    return dict(
        status="Updated",
        stroke=identifier,
        path=definition,
        radius=radius,
        length=length,
        samples=stroke.sample_count,
    )


def paint_paths(session, context, args):
    return paint_strokes(session, context, args)


def paint_strokes(session, context, args):
    from types import SimpleNamespace

    from ..constants import CHANNELS as ALL
    from ..core import layer_stack as stack
    from ..painting import strokes as records
    from .scene_tools import PREFIX

    ts = session.target(context)
    transactions.available(ts)
    before = document.snapshot(ts)
    project = ts.id_data.open_painter
    nearest = surface(ts, PREFIX)
    rng = np.random.default_rng(len(project.strokes) + 1)
    prepared, stray = [], []
    group = "paths" if "paths" in args else "strokes"
    total = 0
    lengths = []
    for index, stroke in enumerate(args[group]):
        try:
            if group == "paths":
                samples, anchors, length = surface_path.build(
                    stroke["points"],
                    stroke["radius"],
                    nearest,
                    **{k: stroke[k] for k in surface_path.DEFAULTS if k in stroke},
                )
                lengths.append(length)
            else:
                samples, anchors = walk(stroke, nearest, rng)
            total += len(samples)
            prepared.append((stroke, samples, anchors))
        except ValueError as error:
            stray.append(f"{group}[{index}]: {error}")
        if total > 60000:
            raise ToolError("Too many samples in one call. Use fewer or wider strokes.")
    if stray:
        # Every one at once: an assistant should not need a round trip per stroke.
        more = f"; and {len(stray) - 8} more" if len(stray) > 8 else ""
        raise ToolError("; ".join(stray[:8]) + more)
    alias = args["id"]
    mask_layer = args.get("mask_layer")
    known = session.living(before).get(alias)
    if known is None and alias in session.made and alias in document.canonical(before):
        known = alias  # painted by an assistant, named by the id get_material shows
    if known is None and not alias.startswith("new:"):
        raise ToolError("id: start with new:, or use an id an assistant painted")
    if known and known not in session.made:
        raise ToolError(
            "Choose a destination an assistant created and the artist has not painted on since, "
            "or start a new one"
        )
    made = []
    try:
        if mask_layer:
            layer = stack_layer(ts, session.resolve(mask_layer, before))
            unlocked(ts, before, layer, known or "new")
            mask = next((m for m in layer.masks if m.id == known), None)
            if mask is None:
                if known:
                    raise ToolError(
                        f"id: {alias} is something else already. With mask_layer, id names the "
                        "painted mask: a new one, such as new:hand_mask, or one of this layer's"
                    )
                if layer.type == "PAINT" and layer.id not in session.made:
                    raise ToolError(
                        "mask_layer: the artist painted this layer, so it stays as it is. Paint "
                        "on a layer of your own above it"
                    )
                mask = layer.masks.add()
                mask.id, mask.name = known or new_id(), args.get("name", "Painted Mask")
                mask.source, mask.stroke_key = "STROKES", new_id()
                known = mask.id
            elif mask.source != "STROKES":
                raise ToolError(f"{alias} is not a painted mask")
            key = mask.stroke_key
        else:
            layer = stack_layer(ts, known) if known else None
            if known:
                unlocked(ts, before, layer)
            if layer is None:
                ts.active_layer = max(0, len(ts.layers) - 1)
                layer = stack.add(ts, "PAINT", args.get("name", "Painted Strokes"))
                known = layer.id
            elif layer.type != "PAINT":
                raise ToolError(f"{alias} is not a paint layer")
            key = records.ensure_key(layer)
        for stroke, samples, anchors in prepared:
            channels = (
                ["BASE_COLOR"]
                if "color" in stroke or (not mask_layer and group == "strokes")
                else []
            )
            channels += [
                c for c in ALL if ("opacity_value" if c == "OPACITY" else c.lower()) in stroke
            ]
            from .values import color

            settings = SimpleNamespace(
                radius=stroke["radius"],
                hardness=stroke.get("hardness", 0.8),
                opacity=stroke.get("opacity", 1.0),
                flow=stroke.get("flow", 1.0),
                accumulate="MAX",
                alpha_image=None,
                projection="SURFACE",
                blend=stroke.get("blend", "PAINT"),
                base_color=color(stroke.get("color", "#808080")),
                roughness=stroke.get("roughness", 0.5),
                metallic=stroke.get("metallic", 0.0),
                height=stroke.get("height", 0.5),
                ao=stroke.get("ao", 1.0),
                opacity_value=stroke.get("opacity_value", 1.0),
                normal=[*stroke.get("normal", [0.5, 0.5, 1.0]), 1.0],
                emission=color(stroke.get("emission", "#000000")),
                depth_limit=1.0,
                reach="SURFACE",
                channels=[c for c in ALL if c in channels] or ["BASE_COLOR"],
            )
            record = records.record(
                project, ts, layer, samples, settings, universal=False, key=key, anchors=anchors
            )
            made.append(record.id)
            if group == "paths":
                record.path_data = surface_path.data(stroke["points"], stroke)
                record.name = args.get("name", "Surface Path") + f" {len(made)}"
            layer = stack_layer(ts, layer.id)
        guard(ts, off_limits(session, ts, before), before, document.snapshot(ts))
    except Exception:
        for index in reversed(range(len(project.strokes))):
            if project.strokes[index].id in made:
                project.strokes.remove(index)
        document.apply(ts, before)
        raise
    session.aliases[alias] = known
    session.made.add(known)
    stack.invalidate(ts)
    for stroke in project.strokes:
        if stroke.id in made:
            sign(stroke)
    if group == "paths":
        for s in project.strokes:
            if s.id in made:
                session.paths[s.id] = (known, content(s))
        project.active_stroke = len(project.strokes) - 1
    session.remember(ts, args.get("name", "Painted strokes"), before, made)
    return dict(
        status="Painted",
        id=alias,
        strokes=len(made),
        **(dict(stroke_ids=made, lengths=lengths) if group == "paths" else {}),
        samples=sum(len(samples) for _, samples, _ in prepared),
        **landing(ts, nearest, known if mask_layer is None else layer.id),
    )


def landing(ts, nearest, destination):
    """On which tagged parts strokes landed, and a note when their layer does not show there.

    A point is taken to the nearest surface. One that lies a little inside a sheet lands on its
    back or on the part behind it, and only a close look at the finished picture tells.
    """
    from .scene_tools import PREFIX

    if not nearest.found or not any(nearest.labels):
        return {}
    where = np.asarray(nearest.found)
    names = sorted({name for flags in nearest.labels for name in flags})
    on = {name: np.zeros(len(where), bool) for name in names}
    for mesh, flags in enumerate(nearest.labels):
        rows = np.flatnonzero(where[:, 0] == mesh)
        for name, values in flags.items():
            on[name][rows] = values[where[rows, 1]]
    shares = {name.removeprefix(PREFIX): round(float(hit.mean()), 2) for name, hit in on.items()}
    rest = round(float((~np.any(list(on.values()), axis=0)).mean()), 2)
    result = dict(
        landed_on={**{k: v for k, v in shares.items() if v}, **({"no tag": rest} if rest else {})}
    )
    shown, limits, layer = np.ones(len(where), bool), [], stack_layer(ts, destination)
    while layer is not None:
        # Several tags on one layer or folder add up; every folder around it narrows them.
        tags = [
            (mask.mesh.attribute, mask.invert)
            for mask in layer.masks
            if mask.enabled and mask.source == "MESH" and mask.mesh.kind == "ATTRIBUTE"
        ]
        if tags and all(name in on for name, _ in tags):
            shown &= np.any([on[name] != inverted for name, inverted in tags], axis=0)
            limits += [name.removeprefix(PREFIX) for name, _ in tags]
        layer = stack_layer(ts, layer.parent_id) if layer.parent_id else None
    if limits and shown.mean() < 0.5:
        result["note"] = (
            f"Only {shown.mean():.0%} of these strokes lie where their layer shows: its masks limit "
            f"it to {', '.join(dict.fromkeys(limits))}. Each point goes to the nearest surface, so "
            "one a little inside a part lands on its back or on what is behind it. Give points on "
            "the outside of the part, or a little off it."
        )
    return result


def stack_layer(ts, identifier):
    return next((layer for layer in ts.layers if layer.id == identifier), None)


# ---- aging and other actions --------------------------------------------------------------


def weather_relief(session, context, args):
    from ..authoring import relief

    ts = session.target(context)
    transactions.available(ts)
    before = document.snapshot(ts)
    source = session.resolve(args["layer"], before)
    unlocked(ts, before, stack_layer(ts, source))
    after, ids = relief.compose(before, source, **{k: v for k, v in args.items() if k != "layer"})
    commit(session, ts, before, after, "Weather relief")
    session.made.update(ids.values())
    return dict(status="Applied", layers=ids, anchor=source + ":out")


def aging_timeline(session, context, args):
    from ..aging import engine, model

    ts = session.target(context, activate=False)
    age = float(ts.aging.age_years)
    construction = engine.construction_of(ts.aging)
    dates = args.get("years", sorted({0.0, age * 0.25, age * 0.5, age * 0.75, age}))
    if max(dates) > age + 1e-5:
        raise ToolError(f"Use dates up to the current age of {age:g} years")
    samples = []
    for year in dates:
        raw, directed = engine.simulate(ts, until=year)
        samples.append(
            dict(
                year=year,
                label=model.label(directed, construction),
                physical=raw.outcomes(),
                directed=directed.outcomes(),
            )
        )
    return dict(
        material=ts.aging.material, age=age, active=bool(engine.folder_of(ts)), samples=samples
    )


def age_material(session, context, args):
    from ..aging import engine

    ts = session.target(context)
    transactions.available(ts)
    before = document.snapshot(ts)
    held = off_limits(session, ts, before)
    kept = engine.export_settings(ts.aging)
    settings = dict(args.get("settings", {}))
    history = {key: settings.pop(key) for key in ("periods", "events") if key in settings}
    try:
        with engine.batch():
            assign(ts.aging, settings, "settings")
            for key, rows in history.items():
                if type(rows) is not list or len(rows) > 32:
                    raise ToolError(f"settings.{key}: expected up to 32 entries")
                records = getattr(ts.aging, key)
                records.clear()
                for index, row in enumerate(rows):
                    assign(records.add(), row, f"settings.{key}[{index}]")
        if args["action"] == "REMOVE":
            engine.remove(ts)
            label = ""
        else:
            label = engine.apply(ts, rebuild=args["action"] == "REBUILD")["label"]
        guard(ts, held, before, document.snapshot(ts))
    except Exception:
        engine.import_settings(ts.aging, kept, kept["folder_id"])
        if document.canonical(document.snapshot(ts)) != document.canonical(before):
            document.apply(ts, before)
        raise
    old = {layer["id"] for layer in before["layers"]}
    session.made |= {layer.id for layer in ts.layers if layer.id not in old}
    session.remember(ts, "Material aging", before, aging=kept)
    result = dict(
        status="Applied", condition=label, folder=ts.aging.folder_id, layers=len(ts.layers)
    )
    if ts.aging.folder_id and before["layers"] and args["action"] != "REMOVE":
        result["note"] = (
            "The Material Aging folder is one complete material on top of the stack and hides "
            "the layers under it. To keep other parts as they were, move it into a part's "
            "folder or give it a MESH mask (edit_stack), then render to check."
        )
    return result


def library_modules(context):
    """The modules module_insert can add, by name: the operator itself knows the artist's own ones
    by their files."""
    from ..ui.modules import module_items

    return {
        value if value.startswith("catalog:") else label: value
        for value, label, _ in module_items(None, context)
        if value != "NONE"
    }


def run_action(session, context, args):
    """A named add-on operator with validated fields, on the layer, mask or object given."""
    name = args["action"]
    if not session.allows(ACTIONS[name]):
        raise ToolError(
            "This action is scene setup, which the artist did not allow. Ask them to tick Set "
            "up this scene in Blender's Assistant tab and start a new session."
        )
    ts = session.target(context)
    transactions.available(ts)
    before = document.snapshot(ts)
    held, resources = off_limits(session, ts, before), transactions.resources()
    operator = getattr(bpy.ops.open_painter, name)
    values = merge({}, operator.get_rna_type(), args.get("values", {}), "values")
    if values.get("action") == "REPLACE_SOURCE":
        raise ToolError(
            "REPLACE_SOURCE overwrites the artist's own mesh and drops its modifiers. Leave the "
            "displaced copy beside it, and ask the artist to replace the mesh in Blender."
        )
    if name == "module_insert":
        known, wanted = library_modules(context), values.get("module", "")
        if wanted not in known:
            raise ToolError("values.module: choose one of " + ", ".join(known))
        values["module"] = known[wanted]
    if "mask" in args and "layer" not in args:
        raise ToolError("Name the mask's layer")
    if "layer" in args:
        identifier = session.resolve(args["layer"], before)
        index = next(i for i, layer in enumerate(ts.layers) if layer.id == identifier)
        ts.active_layer = index
        if "mask" in args:
            wanted = session.aliases.get(args["mask"], args["mask"])
            masks = [i for i, m in enumerate(ts.layers[index].masks) if wanted in (m.id, m.name)]
            if not masks:
                raise ToolError(f"No mask {args['mask']} on this layer")
            ts.layers[index].active_mask = masks[0]
    override, objects = {}, context.view_layer.objects
    selected, chosen = {item for item in objects if item.select_get()}, objects.active
    if "object" in args:
        obj = context.scene.objects.get(args["object"])
        if obj is None:
            raise ToolError(f"No object named {args['object']} in this scene")
        if obj.name not in objects:
            raise ToolError(f"{obj.name} is in a collection that the artist's scene leaves out")
        for item in selected:
            item.select_set(False)
        obj.select_set(True)
        objects.active = obj
        override = dict(object=obj, active_object=obj, selected_objects=[obj])
    context.scene.open_painter.status = ""
    was_active = objects.active
    try:
        with context.temp_override(**override):
            outcome = operator("EXEC_DEFAULT", **values)
        if "FINISHED" not in outcome:
            raise ToolError(context.scene.open_painter.status or "The action could not run")
        after = document.snapshot(ts)
        guard(ts, held, before, after)
    except Exception as error:
        # An operator only knows what it did once it is done, and one that fails halfway leaves
        # the first half behind.
        if document.canonical(document.snapshot(ts)) != document.canonical(before):
            document.apply(ts, before)
        transactions.discard_new(resources)
        for item in objects:
            if item.select_get() != (item in selected):
                item.select_set(item in selected)
        objects.active = chosen
        if isinstance(error, (RuntimeError, TypeError)):  # a report of the operator, a wrong value
            raise ToolError(str(error).strip().removeprefix("Error: ")) from None
        raise
    session.made |= pieces(after) - pieces(before)
    if document.canonical(before) != document.canonical(after):
        session.remember(ts, name, before)
    active = context.view_layer.objects.active
    result = dict(
        status="Done",
        message=message(context.scene.open_painter.status),
        layers=len(ts.layers),
    )
    if active is not None and ("object" in args or active != was_active):
        # The object the action ran on or made. Whatever else is active in the artist's scene
        # has nothing to do with the action, and naming it sends an assistant after it.
        result["active_object"] = active.name
    if name == "bake_doctor":
        from ..baking import doctor

        report = doctor.last(ts)
        if report is not None:
            result["checks"] = report.summary()
            result["findings"] = [
                dict(
                    check=doctor.LABELS.get(item.check, item.check),
                    severity=item.severity,
                    # A check that broke reports the failure's own text: that stays in Blender.
                    message=(
                        "This check could not run. Bake Doctor in Blender shows why."
                        if item.message.startswith(doctor.SKIPPED)
                        else message(item.message)
                    ),
                    **(dict(object=item.object_name) if item.object_name else {}),
                    **(dict(count=item.count) if item.count else {}),
                )
                for item in report.findings[:60]
            ]
    return result
