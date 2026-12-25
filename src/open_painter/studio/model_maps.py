"""The maps a model brings along: what its own materials read from images.

A texture set takes over the material slots of its meshes. What the slots held stays in the file,
and with it the relief of a game model, whose finest detail is in a normal map and not in its
faces. Only an input that shows an image, or a value, as it is counts: behind a ramp or an
inverted gloss map the image is not what the material shows.
"""

from dataclasses import dataclass

import bpy

INPUTS = dict(
    BASE_COLOR="Base Color",
    ROUGHNESS="Roughness",
    METALLIC="Metallic",
    NORMAL="Normal",
    OPACITY="Alpha",
    EMISSION="Emission Color",
)
# A plain value is part of the look here. Elsewhere it is the shader's neutral one.
PLAIN = frozenset({"BASE_COLOR", "ROUGHNESS", "METALLIC"})
COMPONENTS = ("Red", "Green", "Blue", "Alpha")
STEPS = 24  # nodes followed from one input


@dataclass(frozen=True)
class Brought:
    image: object = None
    component: int | None = None  # of a packed map, by COMPONENTS
    uv_map: str = ""  # empty: the one the mesh renders with
    strength: float = 1.0
    value: tuple | float | None = None

    def label(self):
        if self.image is None:
            return None
        if self.component is None:
            return self.image.name
        return f"{self.image.name} ({COMPONENTS[self.component].lower()})"


def _shader(material):
    """The Principled BSDF behind the material's output, or None."""
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    output = material.node_tree.get_output_node("ALL")
    waiting, seen = ([output.inputs["Surface"]] if output else []), set()
    while waiting and len(seen) < STEPS:
        socket = waiting.pop(0)
        for link in socket.links:
            node = link.from_node
            if node.type == "BSDF_PRINCIPLED":
                return node
            if node not in seen:
                seen.add(node)
                waiting += [s for s in node.inputs if s.type == "SHADER" or node.type == "REROUTE"]
    return None


def _layout(node):
    """The UV map an image node reads: its name, "" for the render one, None for anything else."""
    if node.projection != "FLAT":
        return None
    socket = node.inputs["Vector"]
    for _ in range(STEPS):
        if not socket.is_linked:
            return ""
        source, end = socket.links[0].from_node, socket.links[0].from_socket
        if source.type == "UVMAP":
            return source.uv_map
        if source.type == "TEX_COORD":
            return "" if end.name == "UV" else None
        if source.type == "MAPPING":
            still = dict(Location=0.0, Rotation=0.0, Scale=1.0)
            if any(
                source.inputs[key].is_linked
                or any(abs(x - rest) > 1e-6 for x in source.inputs[key].default_value)
                for key, rest in still.items()
                if key in source.inputs
            ):
                return None  # tiled: not one place of the image for one place of the mesh
        elif source.type != "REROUTE":
            return None
        socket = source.inputs[0]
    return None


def _read(socket, channel):
    """What a shader input shows: a Brought, "" when it says nothing, or the node it is lost in."""
    if not socket.is_linked:
        if channel not in PLAIN:
            return ""
        value = socket.default_value
        return Brought(value=tuple(value) if channel == "BASE_COLOR" else float(value))
    component, strength = None, 1.0
    for _ in range(STEPS):
        if not socket.is_linked:
            return ""
        node, end = socket.links[0].from_node, socket.links[0].from_socket
        if node.type == "TEX_IMAGE":
            image, layout = node.image, _layout(node)
            if image is None or image.source not in {"FILE", "GENERATED"} or not all(image.size):
                return node.name
            if layout is None:
                return node.name
            if end.name == "Alpha":
                component = 3
            return Brought(image, component, layout, strength)
        if node.type == "REROUTE":
            socket = node.inputs[0]
        elif node.type == "NORMAL_MAP" and channel == "NORMAL" and node.space == "TANGENT":
            if node.inputs["Strength"].is_linked:
                return node.name
            strength, socket = node.inputs["Strength"].default_value, node.inputs["Color"]
        elif node.type == "SEPARATE_COLOR" and node.mode == "RGB" and component is None:
            component = COMPONENTS.index(end.name)
            socket = node.inputs[0]
        else:
            return node.name
    return node.name


def read(material):
    """({channel: Brought}, {channel: the node its value comes out of}) of one material."""
    shader, found, lost = _shader(material), {}, {}
    if shader is None:
        return found, lost
    for channel, name in INPUTS.items():
        if channel == "EMISSION" and not shader.inputs["Emission Strength"].default_value:
            continue
        item = _read(shader.inputs[name], channel)
        if isinstance(item, Brought):
            found[channel] = item
        elif item:
            lost[channel] = item
    return found, lost


def _fits(ts, material, item):
    """Whether every mesh of the set that wore ``material`` still renders with the item's UV map."""
    from .scene_tools import PACKED, render_uv

    for ref in ts.assignments:
        if ref.object is None or ref.original_material != material:
            continue
        shown = render_uv(ref.object.data)
        if shown is None or (
            shown.name != item.uv_map if item.uv_map else shown.name.startswith(PACKED)
        ):
            return False
    return True


def of_set(ts):
    """[(material, {channel: Brought}, {channel: node}, {channel: Brought laid out elsewhere})]."""
    result = []
    for material in dict.fromkeys(ref.original_material for ref in ts.assignments if ref.object):
        found, lost = read(material)
        moved = {
            c: item for c, item in found.items() if item.image and not _fits(ts, material, item)
        }
        found = {c: item for c, item in found.items() if c not in moved}
        if any(item.image for item in (*found.values(), *moved.values())) or lost:
            result.append((material, found, lost, moved))
    return result


def listed(ts):
    """The images for an answer: {material name: {channel: image name}}."""
    names = {}
    for material, found, _, _ in of_set(ts):
        images = {channel: item.label() for channel, item in found.items() if item.image}
        if images:
            names[material.name] = images
    return names


def separate(image, component):
    """One component of a packed map as an image of its own, at the size of the packed one."""
    from ..constants import OWNER
    from ..core import image_manager

    width, height = image.size
    packed = image_manager.pixels(image).reshape(height, width, 4)
    packed[..., :3] = packed[..., component : component + 1]
    packed[..., 3] = 1
    made = bpy.data.images.new(
        f"{image.name} {COMPONENTS[component]}", width=width, height=height, alpha=False
    )
    made[OWNER] = True
    made.colorspace_settings.name = "Non-Color"
    made.use_fake_user = True
    image_manager.write(made, packed)
    return made


def fields(channel, item):
    """The channel fields that show ``item`` in a fill layer."""
    if item.image is None:
        return dict(color=list(item.value)) if channel == "BASE_COLOR" else dict(value=item.value)
    image = item.image if item.component is None else separate(item.image, item.component)
    if channel != "NORMAL":
        return dict(image=image.name)
    return dict(
        image=image.name, blend_mode="NORMAL_COMBINE", opacity=min(max(item.strength, 0.0), 1.0)
    )
