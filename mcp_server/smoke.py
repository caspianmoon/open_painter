"""Real MCP client and two short-lived simulated Blender transports. No renderer."""

import asyncio
import hashlib
import secrets
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def check(origin):
    device = "opd_" + secrets.token_hex(32)
    token = "opm_" + hashlib.sha256(device.encode()).hexdigest()
    async with httpx.AsyncClient(timeout=24) as device_http:
        url = origin + "/bridge/poll"

        async def poll(body, key=device):
            reply = await device_http.post(
                url, json=body, headers={"Authorization": "Bearer " + key}
            )
            reply.raise_for_status()
            return reply.json()

        health = await device_http.get(origin + "/health")
        assert health.json()["mode"] == "local-blender-relay"
        assert (await device_http.get(origin + "/files/any/textures.zip")).status_code == 404
        assert (
            await device_http.post(url, headers={"Authorization": "Bearer " + token}, json={})
        ).status_code == 401
        assert (await poll({"hello": True}))["ready"]
        async with httpx.AsyncClient(
            timeout=25, headers={"Authorization": "Bearer " + token}
        ) as http:
            async with streamable_http_client(origin + "/mcp", http_client=http) as (r, w, _):
                async with ClientSession(r, w) as session:
                    await session.initialize()
                    names = [t.name for t in (await session.list_tools()).tools]
                    assert set(names) == {
                        "connection_status",
                        "list_materials",
                        "create_texture",
                        "preview_texture",
                        "simulate_aging",
                    }
                    offline = await session.call_tool(
                        "create_texture", {"recipe": {"material": "COPPER"}}
                    )
                    assert offline.isError and "listening" in offline.content[0].text, str(offline)[
                        :250
                    ]
                    task = asyncio.create_task(poll({}))
                    try:
                        await asyncio.sleep(0.65)
                        invalid = await session.call_tool(
                            "create_texture", {"recipe": {"material": "COPPER", "path": "test"}}
                        )
                        assert invalid.isError
                        assert not task.done()
                        args = {
                            "recipe": {
                                "material": "COPPER",
                                "years": 3,
                                "layers": [{"name": "Ink", "mask": "rings", "height": 0.42}],
                            }
                        }
                        result = asyncio.create_task(session.call_tool("create_texture", args))
                        job = await asyncio.wait_for(task, 5)
                        assert job["args"] == args, job
                        ack = asyncio.create_task(
                            poll(
                                {"id": job["id"], "result": {"status": "local-test"}, "hello": True}
                            )
                        )
                        done = await result
                        assert not done.isError and done.structuredContent == {
                            "status": "local-test"
                        }, str(done)[:160]
                        await ack
                    finally:
                        task.cancel()
                    print("RELAY_PASS", names, flush=True)


if __name__ == "__main__":
    asyncio.run(check(sys.argv[1].rstrip("/")))
