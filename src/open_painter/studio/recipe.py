"""One public JSON Schema plus an independent local validator for the Blender sandbox."""

import json
import math
import re
from types import SimpleNamespace

import numpy as np

from ..aging import model
from ..aging.environments import ENVIRONMENTS, EVENT_KINDS, MAINTENANCE, USAGE
from ..aging.materials import MATERIALS
from .presets import LABELS
from .presets import PRESETS as STARTERS


def choice(values, default=None, **options):
    return dict(
        type="string",
        enum=list(values),
        **({"default": default} if default is not None else {}),
        **options,
    )


def number(default=None, low=0, high=1, **options):
    return dict(
        type="number",
        minimum=low,
        maximum=high,
        **({"default": default} if default is not None else {}),
        **options,
    )


def obj(properties, required=()):
    return dict(
        type="object", properties=properties, required=list(required), additionalProperties=False
    )


COLOR = dict(type="string", pattern=r"^#[0-9a-fA-F]{6}$", description="sRGB hex color")
PRESETS = ("custom", *STARTERS)
PATTERNS = ("continuous", "panels", "boards", "brick", "hex")
MASKS = (
    "full",
    "grain",
    "chips",
    "scratches",
    "edges",
    "cavities",
    "stains",
    "veins",
    "cracks",
    "streaks",
    "flecks",
    "hammer",
    "stripes",
    "halftone",
    "rings",
    "brush",
    "crazing",
    "tool_marks",
    "pores",
    "mineral_bloom",
    "rim_wear",
)
LAYER = obj(
    dict(
        name=dict(type="string", minLength=1, maxLength=48, pattern=r"^[^\x00-\x1f\x7f]+$"),
        color=COLOR,
        roughness=number(),
        metallic=number(),
        height=number(),
        opacity=number(1),
        blend=choice(
            (
                "NORMAL",
                "MULTIPLY",
                "SCREEN",
                "OVERLAY",
                "SOFT_LIGHT",
                "DARKEN",
                "LIGHTEN",
                "DIFFERENCE",
            ),
            "NORMAL",
        ),
        mask=choice(
            MASKS,
            "full",
            description="0.19+ adds pores, mineral_bloom, crazing, tool_marks and rim_wear. Horizontal tool marks run along U. Horizontal rim wear exposes the top and bottom of a wrapped strip.",
        ),
        invert=dict(type="boolean", default=False),
        repeats=dict(
            type="integer",
            minimum=1,
            maximum=48,
            default=8,
            description="Pattern frequency for decorative masks",
        ),
        direction=choice(("vertical", "horizontal", "rising", "falling"), "vertical"),
        threshold=number(0, 0, 0.99, description="Remove weak marks from this mask"),
        height_gate=choice(
            ("all", "above", "below"),
            "all",
            description="Live selection from accumulated height below this layer",
        ),
        level=number(0.5),
        feather=number(0.025, 0.001, 0.5),
    ),
    ["name"],
)
EVENT = obj(dict(year=number(None, 0, 120), action=choice(EVENT_KINDS)), ["year", "action"])
SCHEMA = obj(
    dict(
        material=choice(MATERIALS),
        color=COLOR,
        paint=choice(
            ("NONE", "POWDER_COAT", "OIL_PAINT", "ACRYLIC_PAINT", "POLYURETHANE_PAINT", "ENAMEL"),
            "NONE",
        ),
        primer=choice(("NONE", "EPOXY_PRIMER", "ZINC_PRIMER"), "NONE"),
        pattern=choice(PATTERNS, "continuous"),
        years=number(0, 0, 120),
        environment=choice(ENVIRONMENTS, "OUTDOOR_URBAN"),
        usage=choice(USAGE, "MODERATE"),
        maintenance=choice(MAINTENANCE, "OCCASIONAL"),
        events=dict(type="array", items=EVENT, maxItems=12, default=[]),
        seed=dict(type="integer", minimum=0, maximum=2147483647, default=42),
        wear=number(0.45),
        height_distance=number(
            0.012, 0, 0.08, description="Displacement in metres per one-metre tile"
        ),
        occlusion=number(1),
        peeling=number(0.25, description="Raised curling lip on paint breaks"),
        runoff=number(0, description="Directional rain stains drawn down from areas of damage"),
        layers=dict(
            type="array",
            items=LAYER,
            maxItems=12,
            default=[],
            description="Editable fills in bottom-to-top order",
        ),
        mesh_wear=dict(
            type="boolean",
            default=False,
            description="Add edge and dirt generators driven by local baked AO and curvature",
        ),
        normal=choice(("OpenGL", "DirectX"), "OpenGL"),
        resolution=dict(type="integer", enum=[256, 512, 1024], default=512),
    ),
    ["material"],
)


# The archive stores the expanded fields so a saved recipe is independent
# of future catalog changes. Only the input supports the compact form.
INPUT_SCHEMA = obj(
    {
        **SCHEMA["properties"],
        "preset": choice(
            STARTERS,
            description="0.19+ local starting recipe. Supplied fields override it. A layers array replaces all its accent layers.",
        ),
    }
)
INPUT_SCHEMA["anyOf"] = [{"required": ["material"]}, {"required": ["preset"]}]


def validate(value, spec, key="recipe"):
    kind = spec["type"]
    if kind == "object":
        props = spec["properties"]
        if (
            type(value) is not dict
            or set(value) - props.keys()
            or not set(spec["required"]) <= value.keys()
        ):
            raise ValueError(f"Unknown or missing field in {key}")
        return {
            k: validate(value.get(k, s.get("default")), s, k)
            for k, s in props.items()
            if k in value or "default" in s
        }
    if kind == "array":
        if type(value) is not list or len(value) > spec["maxItems"]:
            raise ValueError(f"Invalid {key} list")
        return [validate(v, spec["items"], key) for v in value]
    if kind == "string":
        ok = (
            type(value) is str
            and spec.get("minLength", 0) <= len(value) <= spec.get("maxLength", 64)
            and ("pattern" not in spec or re.fullmatch(spec["pattern"], value))
        )
    elif kind == "boolean":
        ok = type(value) is bool
    else:
        ok = (
            type(value) in ((int,) if kind == "integer" else (float, int))
            and spec.get("minimum", 0) <= value <= spec.get("maximum", 2147483647)
            and math.isfinite(value)
        )
    if not ok or ("enum" in spec and value not in spec["enum"]):
        raise ValueError(f"Invalid {key}")
    return value


def linear(hex_color):
    rgb = np.array(list(bytes.fromhex(hex_color[1:])), np.float32) / 255
    return np.where(rgb < 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


class Recipe:
    def __init__(self, **data):
        preset = None
        if "preset" in data:
            preset = validate(data.pop("preset"), INPUT_SCHEMA["properties"]["preset"], "preset")
            data = STARTERS[preset] | data
        d = validate(data, SCHEMA)
        self.name = (
            LABELS[list(STARTERS).index(preset)] if preset else MATERIALS[d["material"]].name
        )
        self.data = d
        self.color = None
        self.__dict__.update(d)
        self.layers = []
        for layer in d["layers"]:
            if not set(layer).intersection(("color", "roughness", "metallic", "height")):
                raise ValueError("Each layer needs a color, roughness, metallic or height")
            channels = dict.fromkeys(("color", "roughness", "metallic", "height"))
            self.layers.append(SimpleNamespace(**(channels | layer)))
        if any(e["year"] > self.years for e in self.events):
            raise ValueError("Maintenance after the material age")
        if self.paint == "NONE" and (
            self.primer != "NONE" or any(e["action"] == "REPAINT" for e in self.events)
        ):
            raise ValueError("Primer and repaint require a finish")

    def serialize(self):
        return json.dumps(self.data, indent=2, allow_nan=False)

    def simulate(self):
        construction = model.Construction(
            self.material,
            tuple(x for x in (self.primer, self.paint) if x != "NONE"),
            tuple(linear(self.color or "#28627E").tolist()),
        )
        period = model.Segment(
            self.years,
            ENVIRONMENTS[self.environment],
            USAGE[self.usage],
            MAINTENANCE[self.maintenance],
        )
        state = model.simulate(
            construction,
            [period],
            [model.Event(e["year"], e["action"]) for e in self.events],
            seed=self.seed,
        )
        return construction, state
