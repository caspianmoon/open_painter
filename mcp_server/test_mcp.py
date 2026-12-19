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
from open_painter.studio.motifs import motif
from open_painter.studio.presets import PRESETS
from open_painter.studio.recipe import MASKS, SCHEMA, Recipe
from open_painter.studio.render import render
from open_painter.texture_engine.tiles import fields

from . import server, stage


class Local(unittest.TestCase):
    def test_host_schema_and_allowlist(self):
        self.assertEqual(json.loads(stage.manifest()), server.SCHEMA)
        self.assertEqual(server.SCHEMA, SCHEMA)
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
