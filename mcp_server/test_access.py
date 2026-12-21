"""Exercise the hosted policy with a simulated account service and Blender inbox."""

import asyncio
import json
import unittest
from unittest.mock import patch

import httpx

from . import server


class Hosted(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(server, "DOMAIN", "mcp.openpainter.dev"))
        self.relay = server.Relay()
        self.token = "opm_" + "1" * 64
        self.code = server.fingerprint(self.token)
        self.inbox = self.listen()
        self.answer = httpx.Response(200, json={"allowed": False})
        self.requests = []

        async def check(request):
            self.requests.append(request)
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        self.relay.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.MockTransport(check))
        )

    def listen(self):
        inbox = asyncio.get_running_loop().create_future()
        self.relay.waiting[self.token] = inbox
        return inbox

    async def test_denied_discloses_only_activation_and_forwards_nothing(self):
        status = await self.relay.call(self.token, "connection_status", {})
        self.assertTrue(status["requires_activation"])
        self.assertFalse(status["connected"])
        self.assertEqual(status["activation_url"], server.ACCOUNT + "?code=" + self.code)
        self.assertRegex(self.code, "^[a-f0-9]{24}$")
        self.assertNotIn(self.token, str(status))
        for name in server.TOOLS.keys() - {"connection_status"}:
            with self.assertRaisesRegex(ValueError, "Materials"):
                await self.relay.call(self.token, name, {"name": "PrivateAsset"})
        self.assertFalse(self.inbox.done())
        self.assertFalse(self.relay.pending)
        for req in self.requests:
            self.assertEqual(str(req.url), server.VERIFY)
            self.assertEqual(json.loads(req.content), {"code": self.code})
            self.assertNotIn("authorization", req.headers)

    async def test_paid_then_revoked(self):
        self.answer = httpx.Response(200, json={"allowed": True})
        job = asyncio.create_task(self.relay.call(self.token, "inspect_scene", {}))
        instruction = await asyncio.wait_for(self.inbox, timeout=2)
        self.assertEqual(instruction["tool"], "inspect_scene")
        self.relay.waiting.clear()
        await self.relay.poll(
            self.token, {"id": instruction["id"], "result": {"ok": True}, "hello": True}, None
        )
        self.assertEqual(await job, {"ok": True})
        self.answer = httpx.Response(200, json={"allowed": False})
        inbox = self.listen()
        with self.assertRaisesRegex(ValueError, "Materials"):
            await self.relay.call(self.token, "edit_stack", {})
        self.assertFalse(inbox.done())
        self.assertEqual(len(self.requests), 2)

    async def test_fail_closed(self):
        for self.answer in (
            httpx.Response(200, json={"allowed": 1}),
            httpx.Response(200, json={"allowed": "true"}),
            httpx.Response(200, text="invalid"),
            httpx.Response(302, json={"allowed": True}),
            httpx.Response(503, json={"allowed": True}),
            httpx.ReadTimeout("timeout"),
        ):
            with self.assertRaisesRegex(ValueError, "Unable to verify"):
                await self.relay.call(self.token, "inspect_scene", {})
            self.assertFalse(self.inbox.done())

    async def test_concurrent_call_during_verification_cannot_dispatch_twice(self):
        async def busy(*args):
            self.relay.pending[self.token] = ("in_flight", None)
            return True

        with patch.object(server, "check_access", busy):
            with self.assertRaisesRegex(ValueError, "busy"):
                await self.relay.call(self.token, "create_texture", {})
        self.assertFalse(self.inbox.done())
