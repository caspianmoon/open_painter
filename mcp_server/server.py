"""Stateless MCP transport, rendezvous for outbound Blender polls. No renderer or asset storage."""

import asyncio
import hashlib
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

PORT = int(os.getenv("PORT", "8000"))
DOMAIN = os.getenv("OP_RELAY_HOST")
HOST = DOMAIN or f"127.0.0.1:{PORT}"
ORIGIN = ("https://" if DOMAIN else "http://") + HOST
HERE = Path(__file__).resolve().parent
SCHEMA = json.loads((HERE / "tools.json").read_text())
POLL_TIMEOUT = 12
REPLY_TIMEOUT = 70
OFFLINE = "No paired Open Painter is listening. Connect in Blender and configure the session bearer token."
NO_INPUT = {"type": "object", "properties": {}, "additionalProperties": False}


def arguments(apply=False):
    props = {"recipe": SCHEMA}
    if apply:
        props["apply_to_set"] = {
            "type": "boolean",
            "default": False,
            "description": "Append a new editable folder in the authorized texture set. Requires local opt-in.",
        }
    return dict(NO_INPUT, properties=props, required=["recipe"])


TOOLS = {
    "connection_status": (
        "Check whether the paired Blender instance is connected and accepts layer edits.",
        NO_INPUT,
    ),
    "list_materials": (
        "List the local material catalog, climates and complete artist preset recipes.",
        NO_INPUT,
    ),
    "simulate_aging": (
        "Simulate the requested material locally in Open Painter. Returns numerical condition and wear.",
        arguments(),
    ),
    "preview_texture": (
        "Show a 256 px swatch in the artist's local Blender workshop. No pixels leave Blender.",
        arguments(),
    ),
    "create_texture": (
        "Create local PBR PNGs, ORM, 16-bit height, editable .openpaintmaterial and recipe. Optionally append to the authorized set.",
        arguments(True),
    ),
}
server = Server(
    "Open Painter",
    website_url=ORIGIN,
    instructions=(
        "All material work runs in the artist's connected Blender. Use list_materials to find starter recipes. "
        "Preserve the seed for revisions. Preview locally before creation. Apply to a set only when requested. "
        "Report the returned local file location. Never ask the artist to paste their pairing token into chat."
    ),
)


class Relay:
    """One waiting receiver and one single-use response per paired capability."""

    def __init__(self):
        self.waiting = {}
        self.pending = {}

    async def poll(self, token, body, request):
        if token in self.waiting:
            return JSONResponse({"error": "Already polling"}, status_code=409)
        if len(self.waiting) + len(self.pending) >= 256 and token not in self.pending:
            return Response(status_code=503)
        if token in self.pending:
            job, reply = self.pending[token]
            if body.get("id") == job and isinstance(body.get("result"), dict):
                del self.pending[token]
                if not reply.done():
                    reply.set_result(body["result"])
            else:
                return Response(status_code=409)
        if body.get("hello") is True:
            return JSONResponse({"ready": True})
        inbox = asyncio.get_running_loop().create_future()
        self.waiting[token] = inbox
        try:
            end = time.monotonic() + POLL_TIMEOUT
            while time.monotonic() < end:
                await asyncio.wait([inbox], timeout=0.75)
                if inbox.done():
                    return JSONResponse(inbox.result())
                if await request.is_disconnected():
                    break
            return JSONResponse({})
        finally:
            self.waiting.pop(token, None)
            inbox.cancel()

    async def call(self, token, name, args):
        # Allow for the brief HTTPS round trip between consecutive long polls.
        # No job is queued or delivered until the add-on is actually present.
        for attempt in range(11):
            if token in self.pending:
                raise ValueError("This Blender session is busy.")
            inbox = self.waiting.get(token)
            if inbox is not None and not inbox.done():
                break
            if attempt < 10:
                await asyncio.sleep(0.1)
        else:
            if name == "connection_status":
                return {"connected": False, "message": OFFLINE}
            raise ValueError(OFFLINE)
        job = secrets.token_hex(16)
        reply = asyncio.get_running_loop().create_future()
        self.pending[token] = (job, reply)
        inbox.set_result({"id": job, "tool": name, "args": args})
        try:
            answer = await asyncio.wait_for(reply, timeout=REPLY_TIMEOUT)
            if "error" in answer:
                raise ValueError(str(answer["error"])[:160])
            return answer
        except TimeoutError:
            raise ValueError(
                "Blender did not acknowledge in time. Check local results before retrying."
            ) from None
        finally:
            if self.pending.get(token) == (job, reply):
                del self.pending[token]


relay = Relay()


@server.list_tools()
async def list_tools():
    return [
        types.Tool(
            name=name,
            description=desc,
            inputSchema=spec,
            annotations=types.ToolAnnotations(
                readOnlyHint=name in ("list_materials", "connection_status", "simulate_aging"),
                destructiveHint=False,
                openWorldHint=False,
            ),
        )
        for name, (desc, spec) in TOOLS.items()
    ]


def bearer(request, prefix):
    value = request.headers.get("authorization", "")
    if not re.fullmatch("Bearer " + prefix + "[0-9a-f]{64}", value):
        return None
    return value[7:]


@server.call_tool()
async def call_tool(name, args):
    if name not in TOOLS:
        raise ValueError("Unknown tool")
    token = bearer(server.request_context.request, "opm_")
    if not token:
        if name == "connection_status":
            return {"connected": False, "message": OFFLINE}
        raise ValueError(OFFLINE)
    return await relay.call(token, name, args)


async def poll(request):
    device = bearer(request, "opd_")
    if not device:
        return Response(status_code=401)
    # The assistant can send recipes but cannot masquerade as the receiving add-on.
    token = "opm_" + hashlib.sha256(device.encode()).hexdigest()
    raw = bytearray()
    async for part in request.stream():
        if len(raw) + len(part) > 32768:
            return Response(status_code=413)
        raw.extend(part)
    try:
        body = json.loads(raw)
        if type(body) is not dict or set(body) - {"hello", "id", "result"}:
            raise ValueError()
    except (ValueError, RecursionError):
        return Response(status_code=400)
    return await relay.poll(token, body, request)


async def home(request):
    return HTMLResponse(
        (HERE / "index.html").read_text().replace("{{origin}}", ORIGIN),
        headers={
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        },
    )


async def health(request):
    return JSONResponse({"status": "ok", "mode": "local-blender-relay"})


class Limit:
    def __init__(self, app):
        self.app = app
        self.minute = -1
        self.hits = {}
        self.total = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] != "/health":
            req = Request(scope)
            ip = req.client.host if req.client else "-"
            if DOMAIN:
                ip = req.headers.get("x-forwarded-for", ip).split(",")[-1].strip()
            minute = int(time.monotonic() // 60)
            if self.minute != minute:
                self.hits.clear()
                self.minute = minute
                self.total = 0
            if self.hits.get(ip, 0) >= 180 or self.total >= 4000:
                return await Response(status_code=429, headers={"Retry-After": "60"})(
                    scope, receive, send
                )
            self.hits[ip] = self.hits.get(ip, 0) + 1
            self.total += 1
        await self.app(scope, receive, send)


def create_app():
    transport = StreamableHTTPSessionManager(
        app=server,
        json_response=True,
        stateless=True,
        max_request_body_size=32768,
        security_settings=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[HOST],
            allowed_origins=[ORIGIN, "https://openpainter.dev"],
        ),
    )

    @asynccontextmanager
    async def lifespan(app):
        async with transport.run():
            yield

    class Endpoint:
        async def __call__(self, scope, receive, send):
            await transport.handle_request(scope, receive, send)

    app = Starlette(
        lifespan=lifespan,
        routes=[
            Route("/mcp", Endpoint()),
            Route("/bridge/poll", poll, methods=["POST"]),
            Route("/", home),
            Route("/health", health),
        ],
    )
    app.add_middleware(Limit)
    return app


if __name__ == "__main__":
    uvicorn.run(
        create_app(),
        host="0.0.0.0" if DOMAIN else "127.0.0.1",
        port=PORT,
        access_log=False,
        proxy_headers=False,
        limit_concurrency=320,
        log_level="warning",
    )
