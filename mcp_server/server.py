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
PROMPTS = json.loads((HERE / "prompts.json").read_text())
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
# The first 500 characters stand on their own: some clients show a model no more than that.
server = Server(
    "Open Painter",
    version="0.20.0",
    website_url=ORIGIN,
    instructions=(
        "Open Painter textures 3D models in the artist's own Blender: layers, masks, smart materials, mesh "
        "bakes, renders and game-engine exports. Every tool runs there, and every result is an editable "
        "layer stack. Call connection_status first, then describe_fields with topic workflow: it is the "
        "playbook for a result a AAA studio would ship, and it matches the paired add-on's version.\n"
        "Never ask the artist to paste their pairing token into chat. If connection_status answers "
        "requires_activation, show the artist the full activation_url and code, wait until they approve it "
        "in their account, then call connection_status again. Never approve a session for them.\n"
        "On a model: inspect_scene, create_texture_set, list_parts and tag_parts to name what each part is "
        "made of, bake_maps (AO, CURVATURE, POSITION, WORLD_NORMAL), then one folder per tag with a MESH mask "
        "and a library smart material inside it: search_library, then edit_stack add_asset with its master "
        "controls. Add wear, dirt, decals, strokes and relief on your own layers. Look at render_view from "
        "several sides and close up, run measure_material and fix what its checks find before "
        "export_textures. Say plainly what is still weak.\n"
        "Long work answers with status Running: call job_status until it finishes and do not repeat the "
        "request. undo_change takes back your last change to the layers. connection_status lists the tools "
        "and the add-on version the paired Blender supports: add_asset and master controls need 0.20 or newer. "
        "create_texture makes a flat repeating swatch, which is not how to texture a model. Report the "
        "local file locations the tools return."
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
            title=spec["title"],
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


@server.list_prompts()
async def list_prompts():
    return [
        types.Prompt(name=row["name"], title=row["title"], description=row["text"][:160])
        for row in PROMPTS
    ]


@server.get_prompt()
async def get_prompt(name, arguments):
    row = next((item for item in PROMPTS if item["name"] == name), None)
    if row is None:
        raise ValueError(f"No prompt named {name}")
    return types.GetPromptResult(
        description=row["title"],
        messages=[
            types.PromptMessage(
                role="user", content=types.TextContent(type="text", text=row["text"])
            )
        ],
    )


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
