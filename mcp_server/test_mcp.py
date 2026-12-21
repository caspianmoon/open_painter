"""Offline tests. Run in the relay environment with the checkout's NumPy."""

import asyncio
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from open_painter.aging.materials import MATERIALS
from open_painter.studio import contract
from open_painter.studio.motifs import motif
from open_painter.studio.presets import PRESETS
from open_painter.studio.recipe import MASKS, Recipe
from open_painter.studio.render import preview, render
from open_painter.texture_engine.grain import noise
from open_painter.texture_engine.tiles import fields

from . import server, stage


class Local(unittest.TestCase):
    def test_host_schema_and_allowlist(self):
        self.assertEqual(json.loads(stage.manifest()), server.TOOLS)
        self.assertEqual(set(server.TOOLS), set(contract.TOOLS))
        self.assertEqual(
            [f for f in stage.PUBLIC if f.endswith(".py")], ["__init__.py", "server.py"]
        )
        self.assertFalse(
            any(
                s in Path(server.__file__).read_text()
                for s in ("open_painter.", "bpy", "numpy", "OpenEXR")
            )
        )
        with TemporaryDirectory() as d:
            import subprocess

            dest = Path(d) / "relay"
            subprocess.run([sys.executable, stage.__file__, dest], check=True)
            self.assertEqual(
                sorted(x.name for x in dest.rglob("*.py")), ["__init__.py", "server.py"]
            )
            self.assertFalse(list(dest.rglob("*.png")))

    def test_local_validation_independent_of_relay(self):
        for opt in (
            {"url": "file:///etc"},
            {"years": 121},
            {"wear": float("nan")},
            {"seed": True},
            {"color": "not-a-color"},
            {"resolution": 9999},
            {"events": [{"year": 2, "action": "CLEAN"}]},
            {"primer": "ZINC_PRIMER"},
            {"layers": [{"name": "Empty"}]},
            {"layers": [{"name": "Extra", "height": 0.4}] * 13},
            {"layers": [{"name": "X", "color": "#545721", "repeats": 0}]},
            {"events": [{"year": 0, "action": "WIPE"}]},
        ):
            with self.subTest(opt=opt), self.assertRaises(ValueError):
                Recipe(material="COPPER", **opt)

    def test_presets_and_catalog(self):
        for params in [
            *PRESETS.values(),
            *({"material": k, "years": 9, "environment": "COASTAL"} for k in MATERIALS),
        ]:
            with self.subTest(material=params["material"]):
                recipe = Recipe(**params)
                self.assertEqual(Recipe(**json.loads(recipe.serialize())).data, recipe.data)
                layers, maps = render(recipe, 64)
                for k, v in maps.items():
                    self.assertTrue(
                        np.isfinite(v).all() and v.min() >= -1e-6 and v.max() <= 1.000001, k
                    )
                self.assertTrue(
                    all(
                        layer.mask is None
                        or (
                            layer.mask.shape == (64, 64)
                            and layer.mask.min() >= 0
                            and layer.mask.max() <= 1
                        )
                        for layer in layers
                    )
                )

    def test_short_references_expand_to_portable_recipes(self):
        import jsonschema

        schema = contract.TOOLS["create_texture"]["inputSchema"]
        for name, recipe in PRESETS.items():
            params = {"preset": name, "resolution": 1024, "seed": 83}
            jsonschema.validate({"recipe": params}, schema)
            result = Recipe(**params)
            expected = Recipe(**(recipe | {"resolution": 1024, "seed": 83}))
            self.assertEqual(result.data, expected.data)
            self.assertNotIn("preset", json.loads(result.serialize()))
        for invalid in ({}, {"preset": "absent"}, {"preset": None}, {"preset": []}):
            with self.assertRaises(ValueError):
                Recipe(**invalid)
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate({"recipe": invalid}, schema)
        self.assertEqual(Recipe(preset="celadon", layers=[]).layers, [])
        self.assertTrue(Recipe(preset="celadon").layers)

    def test_wrapped_grain_and_wear_placement(self):
        u = np.arange(128, dtype=np.float32)[None, :] / 128
        v = u.T
        np.testing.assert_allclose(noise(u, v, 52, 13, 9), noise(u - 1, v + 1, 52, 13, 9))
        data = fields(128, 517, MATERIALS["BRASS"], "continuous", 0.4)
        rim = motif("rim_wear", 128, 517, 6, "horizontal", data)
        np.testing.assert_array_equal(rim[12:-12], 0)
        self.assertGreater(np.ptp(rim[0]), 0.7)
        lines = motif("tool_marks", 128, 79, 8, "horizontal", data)
        self.assertGreater(np.std(np.diff(lines, axis=0)), 2 * np.std(np.diff(lines, axis=1)))

    def test_relief_and_preview_preserve_source_maps(self):
        _, flat = render(Recipe(preset="pebble_hide", height_distance=0), 128)
        np.testing.assert_array_equal(flat["NORMAL"][..., :2], 0.5)
        _, maps = render(Recipe(preset="pebble_hide"), 128)
        np.testing.assert_allclose(np.linalg.norm(maps["NORMAL"] * 2 - 1, axis=-1), 1, atol=1e-5)
        self.assertGreater(np.ptp(maps["NORMAL"][..., 0]), 0.02)
        reference = {k: v.copy() for k, v in maps.items()}
        photo = preview(maps)
        self.assertTrue(np.isfinite(photo).all() and photo.min() >= 0 and photo.max() <= 1)
        for key in maps:
            np.testing.assert_array_equal(maps[key], reference[key])
        for key in ("BASE_COLOR", "HEIGHT", "ROUGHNESS", "METALLIC"):
            np.testing.assert_array_equal(flat[key], maps[key])

    def test_seed_and_aging_fields(self):
        layers, a = render(Recipe(**PRESETS["shipyard"]), 128)
        _, b = render(Recipe(**PRESETS["shipyard"]), 128)
        for key in a:
            np.testing.assert_array_equal(a[key], b[key])
        _, c = render(
            Recipe(**{**PRESETS["shipyard"], "runoff": 0, "peeling": 0, "occlusion": 0}), 128
        )
        self.assertGreater(np.ptp(a["BASE_COLOR"] - c["BASE_COLOR"]), 0.01)
        self.assertGreater(np.ptp(a["HEIGHT"] - c["HEIGHT"]), 0.01)
        np.testing.assert_array_equal(c["AO"], 1)
        self.assertTrue(any(layer.gate for layer in layers))

    def test_all_motif_orientations(self):
        data = fields(128, 128, MATERIALS["COPPER"], "continuous", 0.7)
        for mask in set(MASKS) - set(data) - {"full"}:
            for direction in ("vertical", "horizontal", "falling", "rising"):
                with self.subTest(mask=mask, direction=direction):
                    x = motif(mask, 128, 12, 6, direction, data)
                    self.assertEqual(x.shape, (128, 128))
                    self.assertGreater(np.ptp(x), 0.1)
                    self.assertTrue(x.min() >= 0 and x.max() <= 1)


class Contract(unittest.TestCase):
    def test_every_tool_is_documented_and_closed(self):
        import jsonschema

        for name, spec in contract.TOOLS.items():
            with self.subTest(tool=name):
                jsonschema.Draft202012Validator.check_schema(spec["inputSchema"])
                self.assertIs(spec["inputSchema"]["additionalProperties"], False)
                self.assertTrue(spec["description"].endswith("."))
                self.assertIn(spec["grant"], ("", "ANY", "SET", "SCENE"))
                self.assertFalse(spec["readOnly"] and spec["destructive"])
                # What a tool needs is the add-on's business, not the public table's.
                self.assertNotIn("grant", server.TOOLS[name])
        for name, spec in contract.OPERATIONS.items():
            jsonschema.Draft202012Validator.check_schema(spec)
            self.assertEqual(spec["properties"]["op"]["enum"], [name])

    def test_addon_checks_arguments_itself(self):
        spec = contract.TOOLS["render_view"]["inputSchema"]
        filled = contract.check({"width": 512}, spec)
        self.assertEqual((filled["view"], filled["width"]), ("FRONT_RIGHT", 512))
        for wrong in (
            {"width": 99999},
            {"width": True},
            {"width": 512.5},
            {"view": "UNDER"},
            {"path": "/etc"},
            {"location": [0, 1]},
            {"location": [0, 1, float("nan")]},
            {"hide": ["a" * 200]},
        ):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                contract.check(wrong, spec)
        tags = contract.TOOLS["tag_parts"]["inputSchema"]
        rules = [{"object": "*"}]
        contract.check({"tags": [{"name": "trim_2", "rules": rules}]}, tags)
        for name in ("Trim", "a b", "../x", ""):
            with self.subTest(name=name), self.assertRaises(ValueError):
                contract.check({"tags": [{"name": name, "rules": rules}]}, tags)


class Device:
    async def is_disconnected(self):
        return False


class Isolation(unittest.IsolatedAsyncioTestCase):
    async def test_two_artists_one_relay(self):
        relay = server.Relay()
        waiters = [
            asyncio.create_task(relay.poll(token, {}, Device())) for token in ("red", "teal")
        ]
        await asyncio.sleep(0)
        call = asyncio.create_task(
            relay.call("red", "create_texture", {"recipe": {"material": "OAK"}})
        )
        red_job = json.loads((await waiters[0]).body)
        self.assertFalse(waiters[1].done())
        with self.assertRaises(ValueError):
            await relay.call("red", "create_texture", {})
        reply = {"id": red_job["id"], "result": {"status": "ok"}, "hello": True}
        await relay.poll("teal", reply, Device())
        self.assertFalse(call.done())
        wrong = await relay.poll("red", {**reply, "id": "wrong"}, Device())
        self.assertEqual(wrong.status_code, 409)
        await relay.poll("red", reply, Device())
        self.assertEqual(await call, {"status": "ok"})
        waiters[1].cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiters[1]
        self.assertFalse(relay.waiting or relay.pending)
        self.assertFalse((await relay.call("red", "connection_status", {}))["connected"])

    async def test_expired_job_never_replayed(self):
        relay = server.Relay()
        with patch.object(server, "REPLY_TIMEOUT", 0.025):
            wait = asyncio.create_task(relay.poll("user", {}, Device()))
            await asyncio.sleep(0)
            with self.assertRaisesRegex(ValueError, "acknowledge"):
                await relay.call("user", "create_texture", {})
            job = json.loads((await wait).body)
            self.assertFalse(relay.waiting or relay.pending)
            await relay.poll("user", dict(hello=True, id=job["id"], result={"ok": 1}), Device())
            with self.assertRaisesRegex(ValueError, "listening"):
                await relay.call("user", "create_texture", {})

    async def test_picture_becomes_image_content(self):
        answer = {"status": "Rendered", "image": {"mime": "image/jpeg", "data": "QUJD"}}
        blocks, structured = server.content(answer)
        self.assertEqual([block.type for block in blocks], ["image", "text"])
        self.assertEqual(structured, {"status": "Rendered"})
        self.assertNotIn("QUJD", blocks[1].text)
        self.assertEqual(server.content({"status": "ok"}), {"status": "ok"})
        for picture in (
            {"mime": "text/html", "data": "QUJD"},
            {"mime": "image/png", "data": "<b>"},
            "x",
        ):
            with self.assertRaises(ValueError):
                server.content({"image": picture})


class Pipe:
    """Blender's side of the companion, scripted: (after this many waits, message)."""

    def __init__(self, *script):
        self.script, self.sent, self.inbox, self.waits = list(script), [], [], 0

    def emit(self, **message):
        self.sent.append(message)

    def pump(self, timeout=0.0):
        self.waits += bool(timeout)
        while self.script and self.script[0][0] <= self.waits:
            self.inbox.append(self.script.pop(0)[1])

    def take(self):
        messages, self.inbox = self.inbox, []
        return messages


class Companion(unittest.TestCase):
    """The helper process answers for Blender while its main thread is busy."""

    def desk(self, *script, hold=0.0):
        folder = str(Path(contract.__file__).parents[1] / "ai")
        sys.path.insert(0, folder)
        try:
            import mcp_companion
        finally:
            sys.path.remove(folder)
        self.companion = mcp_companion
        pipe = Pipe(*script)
        return mcp_companion.Desk(pipe, hold), pipe

    def test_quick_request_returns_directly(self):
        desk, pipe = self.desk((1, {"id": "a", "result": {"status": "ok"}}), hold=5)
        self.assertEqual(desk.handle({"id": "a", "tool": "edit_stack"}), {"status": "ok"})
        self.assertEqual(len(pipe.sent), 1)
        self.assertEqual(desk.status()["status"], "Idle")

    def test_long_request_becomes_a_job(self):
        desk, pipe = self.desk()
        self.assertEqual(desk.handle({"id": "a", "tool": "bake_maps"})["status"], "Running")
        pipe.inbox.append({"id": "a", "progress": "Baking ao (1 of 2)"})
        self.assertEqual(
            desk.handle({"id": "b", "tool": "job_status"})["progress"], "Baking ao (1 of 2)"
        )
        busy = desk.handle({"id": "c", "tool": "edit_stack"})
        self.assertIn("Baking ao", busy["error"])
        self.assertTrue(desk.handle({"id": "d", "tool": "connection_status"})["connected"])
        self.assertEqual(len(pipe.sent), 1)  # nothing else reached Blender
        pipe.inbox.append({"id": "other", "result": {"status": "wrong"}})
        self.assertEqual(desk.handle({"id": "e", "tool": "job_status"})["status"], "Running")
        pipe.inbox.append({"id": "a", "result": {"status": "Baked"}})
        for _ in range(2):  # a lost answer can be read again
            done = desk.handle({"id": "f", "tool": "job_status"})
            self.assertEqual(done, {"tool": "bake_maps", "status": "Baked"})
        self.assertEqual(desk.handle({"id": "g", "tool": "edit_stack"})["status"], "Running")
        self.assertEqual(len(pipe.sent), 2)

    def test_oversized_result_and_relay_override(self):
        self.desk()
        body = self.companion.packed("a", {"data": "x" * self.companion.MAX_REPLY})
        self.assertIn("too large", json.loads(body)["result"]["error"])
        self.assertLess(self.companion.MAX_REPLY, server.MAX_REPLY)
        relay = self.companion.relay
        official = (True, "mcp.openpainter.dev")
        self.assertEqual(relay({}), official)
        self.assertEqual(
            relay({"OPEN_PAINTER_RELAY": "http://127.0.0.1:8123"}), (False, "127.0.0.1:8123")
        )
        for other in (
            "http://example.com",
            "https://example.com",
            "http://127.0.0.1:80@example.com",
            "http://10.0.0.1:80",
        ):
            self.assertEqual(relay({"OPEN_PAINTER_RELAY": other}), official)
