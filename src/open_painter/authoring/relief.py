"""Compose an editable relief finish above a stack position, without a mesh bake."""

from ..evaluation.anchors import output_id
from ..utils.ids import new_id
from . import assets, commands, document

# Linear surface reflectance, metalness and roughness. Cavity deposits are dielectric.
FINISHES = {
    "STEEL": ("Oiled steel", (0.56, 0.60, 0.64), 1.0, 0.23, (0.047, 0.028, 0.016), 0.68),
    "BRASS": ("Antique brass", (0.84, 0.51, 0.18), 1.0, 0.24, (0.049, 0.075, 0.047), 0.71),
    "COPPER": ("Verdigris copper", (0.92, 0.46, 0.28), 1.0, 0.29, (0.035, 0.18, 0.135), 0.81),
    "LEATHER": ("Burnished leather", (0.25, 0.097, 0.031), 0.0, 0.31, (0.039, 0.013, 0.005), 0.83),
    "CERAMIC": ("Glazed ceramic", (0.74, 0.66, 0.48), 0.0, 0.58, (0.063, 0.044, 0.028), 0.77),
    "STONE": ("Weathered limestone", (0.63, 0.56, 0.43), 0.0, 0.69, (0.14, 0.115, 0.068), 0.92),
}


def compose(
    before,
    source,
    finish="STEEL",
    radius=3.0,
    wear=0.7,
    deposit=0.5,
    occlusion=0.65,
    fine=0.6,
    breakup=0.45,
    seed=7,
):
    """Return a new document and IDs. The output anchor includes the source's own masks."""
    after = document.clone(before)
    layers = after["layers"]
    target = commands.find(layers, source)
    enabled = {p["channel"] for p in target["channels"] if p["enabled"]}
    if not enabled.intersection({"HEIGHT", "NORMAL"}):
        raise ValueError("Enable Height or Normal on the source layer first")
    if not target["visible"]:
        raise ValueError("Show the source layer first")
    if not any((wear, deposit, occlusion)):
        raise ValueError("Set at least one of wear, deposit or occlusion above zero")
    title, rim, metal, gloss, dirt, matte = FINISHES[finish]
    target["publish_output"] = True
    anchor = output_id(source)
    folder = assets.new_layer(new_id(), title + " relief", "FOLDER", target["parent_id"])
    folder["group_mode"] = "PASSTHROUGH"
    added = [folder]
    ids = {"folder": folder["id"]}

    def add(role, name, kind, opacity, channels, variation, frequency, gain):
        if not opacity:
            return
        layer = assets.new_layer(new_id(), name, parent_id=folder["id"])
        layer["opacity"] = opacity
        for prop in layer["channels"]:
            key = prop["channel"]
            prop["enabled"] = key in channels
            if key in channels:
                value = channels[key]
                rgb = value if isinstance(value, tuple) else (value,) * 3
                prop.update(value=rgb[0], color=[*rgb, 1.0])
                if key == "AO":
                    prop["blend_mode"] = "MULTIPLY"
        mask = document.defaults("OP_Mask")
        mask.update(
            id=new_id(),
            source="GENERATOR",
            name=name,
            generator=kind,
            detail_height_anchor=anchor if "HEIGHT" in enabled else "",
            detail_normal_anchor=anchor if "NORMAL" in enabled else "",
            detail_fine=fine,
            detail_radius=radius,
            contrast=gain,
            amount=0.5,
            noise_strength=variation,
            noise_scale=frequency,
            seed=seed + len(added),
        )
        layer["masks"].append(mask)
        added.append(layer)
        ids[role] = layer["id"]

    add(
        "deposit",
        "Recess deposits",
        "RELIEF_CAVITY",
        deposit,
        dict(BASE_COLOR=dirt, ROUGHNESS=matte, METALLIC=0.0),
        breakup,
        38.0,
        1.25,
    )
    add(
        "wear",
        "Exposed rims",
        "RELIEF_WEAR",
        wear,
        dict(BASE_COLOR=rim, ROUGHNESS=gloss, METALLIC=metal),
        breakup,
        96.0,
        1.45,
    )
    add("occlusion", "Contact shadows", "RELIEF_AO", occlusion, dict(AO=0.08), 0.0, 1.0, 1.6)
    subtree = commands.scope_ids(after, source)
    index = max(i for i, layer in enumerate(layers) if layer["id"] in subtree) + 1
    layers[index:index] = added
    return after, ids
