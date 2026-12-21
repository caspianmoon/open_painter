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

import httpx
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
TOOLS = json.loads((HERE / "tools.json").read_text())
POLL_TIMEOUT = 12
REPLY_TIMEOUT = 70
MAX_REQUEST = 256 * 1024
# Only a device that owes an answer may send a large body: pictures come back this way.
MAX_POLL = 32 * 1024
MAX_REPLY = 3 * 1024 * 1024 + 1024
OFFLINE = "No paired Open Painter is listening. Connect in Blender and configure the session bearer token."
IMAGE_TYPES = ("image/jpeg", "image/png")
ACCOUNT = "https://openpainter.dev/account/mcp"
VERIFY = "https://openpainter.dev/api/v1/billing/mcp/verify"
UNAVAILABLE = "Unable to verify MCP access. No request was sent to Blender. Try again shortly."
server = Server(
    "Open Painter",
    website_url=ORIGIN,
    instructions=(
        "All work runs in the artist's connected Blender. Never ask the artist to paste their pairing token into "
        "chat. Call connection_status first. If requires_activation, show the artist the full "
        "activation_url and code, wait for them to approve it in their account, then retry "
        "connection_status. Never approve a session for them. Report the returned local file locations.\n"
        "To texture a model, author its material on the mesh and its UVs: inspect_scene, create_texture_set (work "
        "at 1024), list_parts, then tag_parts to name what each part is made of. Use bake_maps for AO, CURVATURE, "
        "POSITION and WORLD_NORMAL so wear, dirt and runoff follow the shape. Read describe_fields topics "
        "'operations', 'mask' and 'catalogs', then build layers with edit_stack: one folder per material, masked "
        "by its tag, with base, variation, wear and dirt layers. search_library and author_material insert "
        "ready-made smart materials. Use add_decal for lettering and signs and paint_strokes for hand-placed "
        "marks. Check connection_status for the local add-on version and supported tools first. With 0.18+ "
        "use paint_paths and edit_path for repeated details, weather_relief for worn raised edges and "
        "contact shadows, aging_timeline to plan AGE masks and measure_material to check each folder's "
        "contribution. Check render_view from several sides and close up before export_textures.\n"
        "Long work returns status Running: call job_status until it finishes, and do not repeat the request. "
        "create_texture makes a flat repeating swatch, which is not how to texture a model; for swatches start "
        "from list_materials, keep the seed for revisions and preview before creating. Use only presets the paired add-on "
        'lists. With 0.19+ pass a short recipe such as {"preset":"pebble_hide","resolution":1024} '
        "to preview_texture or create_texture. For custom layers try pores, crazing, mineral_bloom, tool_marks and rim_wear for detail. "
        "For convincing materials use a close preview to check the physical scale of the grain and relief."
    ),
)


def fingerprint(token):
    """Public session identifier. Neither the client nor device credential goes to billing."""
    return hashlib.sha256(("openpainter-mcp-v1:" + token).encode("ascii")).hexdigest()[:24]


async def check_access(client, code):
    if client is None:
        raise ValueError(UNAVAILABLE)
    try:
        response = await client.post(VERIFY, json={"code": code})
        result = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError, RecursionError):
        raise ValueError(UNAVAILABLE) from None
    if not isinstance(result, dict) or type(result.get("allowed")) is not bool:
        raise ValueError(UNAVAILABLE)
    return result["allowed"]


class Relay:
    """One waiting receiver and one single-use response per paired capability."""

    def __init__(self):
        self.waiting = {}
        self.pending = {}
        self.client = None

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

    async def receiver(self, token):
        # Allow for the brief HTTPS round trip between consecutive long polls.
        # No job is queued or delivered until the add-on is actually present.
        for attempt in range(11):
            if token in self.pending:
                raise ValueError("This Blender session is busy.")
            inbox = self.waiting.get(token)
            if inbox is not None and not inbox.done():
                return inbox
            if attempt < 10:
                await asyncio.sleep(0.1)
        return None

    async def call(self, token, name, args):
        inbox = await self.receiver(token)
        if inbox is not None and DOMAIN:
            code = fingerprint(token)
            if not await check_access(self.client, code):
                url = f"{ACCOUNT}?code={code}"
                message = (
                    "Hosted MCP requires Materials+ or paid Teams. Open this link yourself and "
                    f"approve the matching session, then retry connection_status: {url}"
                )
                if name == "connection_status":
                    return {
                        "connected": False,
                        "requires_activation": True,
                        "activation_url": url,
                        "code": code,
                        "message": message,
                    }
                raise ValueError(message)
            # Long polling can roll over, disconnect or accept a different job during verification.
            inbox = await self.receiver(token)
        if inbox is None:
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
                raise ValueError(str(answer["error"])[:600])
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
            description=spec["description"],
            inputSchema=spec["inputSchema"],
            annotations=types.ToolAnnotations(
                readOnlyHint=spec["readOnly"],
                destructiveHint=spec["destructive"],
                openWorldHint=False,
            ),
        )
        for name, spec in TOOLS.items()
    ]


def content(answer):
    """A picture travels as MCP image content beside the plain result."""
    picture = answer.pop("image", None)
    if picture is None:
        return answer
    if (
        type(picture) is not dict
        or picture.get("mime") not in IMAGE_TYPES
        or type(picture.get("data")) is not str
        or not re.fullmatch("[A-Za-z0-9+/]+={0,2}", picture["data"])
    ):
        raise ValueError("Blender returned an unreadable picture.")
    return (
        [
            types.ImageContent(type="image", mimeType=picture["mime"], data=picture["data"]),
            types.TextContent(type="text", text=json.dumps(answer)),
        ],
        answer,
    )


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
    return content(await relay.call(token, name, args))


async def poll(request):
    device = bearer(request, "opd_")
    if not device:
        return Response(status_code=401)
    # The assistant can send recipes but cannot masquerade as the receiving add-on.
    token = "opm_" + hashlib.sha256(device.encode()).hexdigest()
    limit = MAX_REPLY if token in relay.pending else MAX_POLL
    raw = bytearray()
    async for part in request.stream():
        if len(raw) + len(part) > limit:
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
        (HERE / "index.html")
        .read_text()
        .replace("{{origin}}", ORIGIN)
        .replace("{{hosted}}", "" if DOMAIN else "hidden"),
        headers={
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        },
    )


async def health(request):
    return JSONResponse(
        {
            "status": "ok",
            "mode": "local-blender-relay",
            "access": "subscription" if DOMAIN else "local",
        }
    )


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
        max_request_body_size=MAX_REQUEST,
        security_settings=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[HOST],
            allowed_origins=[ORIGIN, "https://openpainter.dev"],
        ),
    )

    @asynccontextmanager
    async def lifespan(app):
        async with (
            transport.run(),
            httpx.AsyncClient(timeout=5, follow_redirects=False, trust_env=False) as client,
        ):
            relay.client = client
            try:
                yield
            finally:
                relay.client = None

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
