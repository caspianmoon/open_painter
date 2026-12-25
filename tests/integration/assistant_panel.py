"""The Assistant tab's pairing panel: what an artist reads before and during a session, and
what its buttons hand to their assistant. Drawn into a recorder, so no window is needed.
"""

import sys
import traceback
from pathlib import Path
from types import SimpleNamespace

import bpy

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests/integration"))
from ui_layout_recorder import Recorder

import open_painter
from open_painter.core import texture_set_manager as sets
from open_painter.studio import bridge, clients
from open_painter.studio import session as sessions
from open_painter.ui import material_director
from open_painter.ui import workshop as panel

TOKEN = "op_test_0123456789abcdef"


class Line:
    def send(self, message):
        pass

    def poll(self):
        return []

    def close(self):
        pass


def clipboard():
    """What the copy buttons write from here on: a background Blender has no clipboard to read."""
    taken = []
    panel.to_clipboard = lambda wm, text: taken.append(text)
    return taken


def draw():
    layout = Recorder()
    panel.OP_PT_assistant.draw(SimpleNamespace(layout=layout), bpy.context)
    return layout


def actions(layout):
    return [item["props"].get("action") for item in layout.operators("open_painter.workshop_pair")]


def pair(action):
    return bpy.ops.open_painter.workshop_pair(action=action)


def placement():
    assert bpy.types.OP_PT_assistant is panel.OP_PT_assistant
    tab = [panel.OP_PT_assistant, material_director.OP_PT_material_director, panel.OP_PT_workshop]
    assert all(cls.bl_category == "Assistant" for cls in tab)
    # Pairing comes first, then the built-in assistant, then the swatch workshop.
    assert [cls.bl_order for cls in tab] == sorted({cls.bl_order for cls in tab}), tab
    assert len({cls.bl_label for cls in tab}) == 3


def before(ts):
    s = bpy.context.window_manager.open_painter_workshop
    assert not (s.allow or s.setup or s.share), "permissions start off"
    layout = draw()
    assert actions(layout) == ["CONNECT"] and layout.contains("Start a Session")
    assert layout.operators("wm.url_open")[0]["props"]["url"] == "https://mcp.openpainter.dev/"
    shown = {item["name"]: item["text"] for item in layout.props()}
    assert shown == {
        "allow": f"Edit {ts.name}",
        "setup": "Set up this scene",
        "share": "See its renders",
    }
    assert layout.contains("Nothing ticked: it only makes swatches")
    s.setup = True
    assert not draw().contains("Nothing ticked")
    s.setup = False
    # No client or key is offered before a session exists, and the copy buttons copy nothing.
    assert not layout.props("client") and not layout.contains("Copy Setup")
    taken = clipboard()
    for action in ("SETUP", "TOKEN", "CONFIG"):
        assert panel.copied(action, s) is None and pair(action) == {"FINISHED"}
    assert taken == [], taken


def during(ts):
    s = bpy.context.window_manager.open_painter_workshop
    bridge.connection, bridge.token, bridge.label = Line(), TOKEN, "Connected"
    bridge.session = sessions.Session(bpy.context, {"SET", "SCENE", "VIEWS"}, ts.id)
    layout = draw()
    assert layout.labels()[0] == "Connected"
    assert layout.contains(f"Editing {ts.name}") and layout.contains("Sees its renders")
    assert actions(layout) == ["SETUP", "PROMPT", "TOKEN", "CONFIG", "DISCONNECT"], actions(layout)
    assert [item["name"] for item in layout.props()] == ["client", "starter"]
    # The two steps an artist follows, in order, then the way out.
    text = layout.text
    assert (
        text.index("1. Connect your assistant")
        < text.index("Copy Setup")
        < text.index("2. Tell it what to do")
        < text.index("Copy First Message")
        < text.index("End Session")
    )
    assert not layout.contains("What it changed")

    bridge.session.grants = {"SCENE"}
    bridge.session.current = ""
    layout = draw()
    assert layout.contains("Can set up this scene") and layout.contains("Renders stay here")
    bridge.session.grants = set()
    assert draw().contains("Swatches only: no scene access")
    bridge.session.grants, bridge.session.current = {"SET", "VIEWS"}, ts.id

    # What the assistant did, newest first, at most five.
    bridge.session.changes.extend(dict(summary=f"Change {index}") for index in range(7))
    layout = draw()
    done = [label for label in layout.labels() if label.startswith("Change ")]
    assert done == [f"Change {index}" for index in (6, 5, 4, 3, 2)], done
    assert layout.contains("What it changed (Ctrl+Z undoes)")

    # Every client in the menu gets a setup that carries this session's address and key, and the
    # panel says where it goes.
    taken = clipboard()

    def copies(action, expected):
        text, said = panel.copied(action, s)
        assert text == expected and said.startswith("Copied"), (action, text)
        assert pair(action) == {"FINISHED"}
        assert taken[-1] == expected, (action, taken[-1])

    keys = [item.identifier for item in s.bl_rna.properties["client"].enum_items]
    assert keys == [key for key, _, _ in clients.CLIENTS] and len(keys) >= 7
    for key in keys:
        s.client = key
        expected = clients.setup(key, bridge.endpoint(), TOKEN)
        assert bridge.endpoint() in expected and TOKEN in expected, key
        copies("SETUP", expected)
        assert clients.WHERE[key] in panel.copied("SETUP", s)[1]
        # The panel shows all of where it goes, wrapped: the same words in the same order.
        hint = "".join("".join(draw().labels()).split())
        assert "".join(clients.WHERE[key].split()) in hint, (key, hint)
    starters = [item.identifier for item in s.bl_rna.properties["starter"].enum_items]
    assert starters == [key for key, _, _ in clients.PROMPTS]
    for key in starters:
        s.starter = key
        assert "Open Painter" in clients.PROMPT_TEXT[key] and TOKEN not in clients.PROMPT_TEXT[key]
        copies("PROMPT", clients.PROMPT_TEXT[key])
    copies("TOKEN", TOKEN)
    copies("CONFIG", bridge.config())
    assert TOKEN in bridge.config()

    # Each button says what it does before it is pressed, and names the key as a secret.
    described = {
        action: panel.OP_OT_workshop_pair.description(bpy.context, SimpleNamespace(action=action))
        for action in ("CONNECT", "DISCONNECT", "TOKEN", "CONFIG", "SETUP", "PROMPT", "OUTPUT")
    }
    assert all(described.values()) and len(set(described.values())) == len(described)
    assert all(
        "password" in described[key] or "key" in described[key]
        for key in ("TOKEN", "CONFIG", "SETUP")
    )


def main():
    open_painter.register()
    try:
        placement()
        scene = bpy.context.scene
        cube = scene.objects.get("Cube")
        if cube is None:
            bpy.ops.mesh.primitive_cube_add()
            cube = bpy.context.active_object
        ts = sets.create(scene, "Prop", 512)
        sets.assign(scene, ts, cube)
        before(ts)
        ts = scene.open_painter.texture_sets[0]
        during(ts)
        print("ASSISTANT_PANEL_PASS", flush=True)
    finally:
        bridge.connection = bridge.session = None
        bridge.token, bridge.label = "", "Disconnected"
        open_painter.unregister()


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
