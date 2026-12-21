"""Pair an isolated Blender process with a local relay, or opt into the hosted subscription test."""

import asyncio
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
RELAY = os.getenv("OPEN_PAINTER_RELAY", "http://127.0.0.1:8000").rstrip("/")
ENDPOINT = RELAY + "/mcp"


async def client():
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    key = sys.stdin.readline().strip()
    async with httpx.AsyncClient(timeout=60, headers={"Authorization": "Bearer " + key}) as http:
        async with streamable_http_client(ENDPOINT, http_client=http) as (r, w, _):
            async with ClientSession(r, w) as session:
                await session.initialize()

                async def call(name, **args):
                    result = await session.call_tool(name, args)
                    assert not result.isError, (name, str(result)[:220])
                    assert all(block.type == "text" for block in result.content)
                    return result.structuredContent

                status = await call("connection_status")
                if status.get("requires_activation"):
                    print("Approve this test session:", status["activation_url"], flush=True)
                    for _ in range(30):
                        await asyncio.sleep(2)
                        status = await call("connection_status")
                        if not status.get("requires_activation"):
                            break
                assert status.get("can_apply"), status
                assert {
                    "paint_paths",
                    "edit_path",
                    "measure_material",
                    "weather_relief",
                    "aging_timeline",
                }.issubset(status["tools"])
                seam = dict(
                    points=[[-0.8, -1.0, 0.6], [0.8, -1.0, 0.6]],
                    radius=0.08,
                    height=0.85,
                    pattern="DOTS",
                    pitch=4,
                )
                result = await call("paint_paths", id="new:seam", paths=[seam])
                sid = result["stroke_ids"][0]
                await call("edit_path", stroke=sid, changes={"pattern": "LINE"})
                finish = await call("weather_relief", layer="new:seam", finish="BRASS")
                measured = await call(
                    "measure_material",
                    layer=finish["layers"]["folder"],
                    channels=["HEIGHT", "AO"],
                    size="128",
                )
                assert measured["channels"]["AO"]["contribution"]["changed"] > 0
                assert measured["channels"]["HEIGHT"]["contribution"]["changed"] == 0
                assert (await call("aging_timeline", years=[0]))["samples"][0]["year"] == 0
                for _ in range(3):
                    await call("undo_change")
                print("SURFACE_TOOLS_PASS", status["addon_version"], flush=True)
                catalog = await call("list_materials")
                assert len(catalog["materials"]) == 35
                assert {"kintsugi", "pebble_hide", "celadon"} <= catalog["presets"].keys()
                recipe = {"preset": "pebble_hide", "resolution": 512}
                condition = await call("simulate_aging", recipe=recipe)
                assert "outcomes" in condition
                swatch = await call("preview_texture", recipe=recipe)
                assert swatch["size"] == 256
                saved = await call("create_texture", recipe=recipe, apply_to_set=True)
                assert saved["status"] == "Applied in Blender" and saved["layers"] > 4
                assert "bundle" not in saved
                print("REMOTE_CLIENT_PASS", saved["size"], saved["layers"], flush=True)


def inside():
    import bpy

    import open_painter
    from open_painter.core import texture_set_manager as sets
    from open_painter.studio import bridge, workshop
    from open_painter.studio.session import Session

    open_painter.register()
    scene = bpy.context.scene
    ts = sets.create(scene, "MCP fixture", 512)
    sets.assign(scene, ts, bpy.context.object)
    workshop.OUTPUT = ROOT / ".blender-test" / "mcp" / "connected"
    process = None
    try:
        bridge.connect(bpy.context, True, share_previews=True)
        paired = bridge.session
        bridge.session = None
        job = {
            "id": "a" * 32,
            "tool": "create_texture",
            "args": {"recipe": {"material": "COPPER"}, "apply_to_set": True},
        }
        assert "error" in bridge.dispatch(job) and not ts.layers
        bridge.session = Session(bpy.context, ["SET"], "other-set")
        job["id"] = "b" * 32
        assert "error" in bridge.dispatch(job) and not ts.layers
        bridge.session = paired
        assert "error" in bridge.dispatch(job) and not ts.layers
        deadline = time.monotonic() + 30
        while not bridge.label.startswith("Connected"):
            assert time.monotonic() < deadline, bridge.label
            assert bridge.tick() is not None, bridge.label
            time.sleep(0.08)
        print("BLENDER_PAIRED", flush=True)
        process = subprocess.Popen(
            [os.environ["OP_TEST_CLIENT"], str(Path(__file__).absolute()), "--client"],
            stdin=subprocess.PIPE,
            text=True,
        )
        process.stdin.write(bridge.token + "\n")
        process.stdin.close()
        deadline = time.monotonic() + 100
        while process.poll() is None:
            assert time.monotonic() < deadline, bridge.label
            assert bridge.tick() is not None, bridge.label
            time.sleep(0.07)
        assert process.returncode == 0, workshop.status
        assert ts.layers[0].type == "FOLDER" and len(ts.layers) > 5
        assert (workshop.latest / "height.png").read_bytes()[24] == 16
        with ZipFile(workshop.latest / "surface.openpaintmaterial") as z:
            assert z.testzip() is None
        bridge.disconnect()
        assert bridge.session is None and bridge.connection is None
        assert not bridge.token and not bpy.app.timers.is_registered(bridge.tick)
        print("LOCAL_ADDON_PASS", workshop.latest, flush=True)
    finally:
        if process and process.poll() is None:
            process.kill()
            process.wait()
        open_painter.unregister()


def launch():
    sys.path.insert(0, str(ROOT / "scripts"))
    from blender_test_profile import isolated_environment

    with tempfile.TemporaryDirectory(prefix="op-pair-") as p:
        env = isolated_environment(p)
        env["OPEN_PAINTER_RELAY"] = RELAY
        env["OP_TEST_CLIENT"] = sys.executable
        command = [
            sys.executable,
            str(ROOT / "scripts/run_guarded.py"),
            "--cap-gb",
            "3",
            "--start-gb",
            "2",
            "--",
            os.getenv("BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender"),
            "--background",
            "--factory-startup",
            "--online-mode",
            "--python-exit-code",
            "1",
            "--python",
            str(Path(__file__).absolute()),
        ]
        subprocess.run(command, env=env, cwd=ROOT, check=True)


if __name__ == "__main__":
    if "bpy" in sys.modules:
        with tempfile.TemporaryDirectory() as temp:
            package = os.getenv("OP_MCP_TEST_ZIP")
            if package:
                with ZipFile(package) as z:
                    z.extractall(Path(temp) / "open_painter")
            sys.path.insert(0, temp if package else str(ROOT / "src"))
            inside()
    elif "--client" in sys.argv:
        asyncio.run(client())
    else:
        launch()
