"""Main-thread dispatcher. A session lives only in memory and ends on file change."""

import hashlib
import json
import re
import secrets
import time

import bpy
from bpy.app.handlers import persistent

from ..ai.session import redraw
from ..ai.transport import Connection
from . import workshop

ENDPOINT = "https://mcp.openpainter.dev/mcp"
connection = None
token = ""
authorized = None
label = "Disconnected"
expires = 0
received = set()
creations = 0
pending = None
answer = None


def connect(context, allow_edits=False):
    global connection, token, authorized, expires, label
    if not bpy.app.online_access:
        raise ValueError("Enable Allow Online Access in Blender preferences first.")
    if connection:
        raise ValueError("A session is already connected.")
    target = workshop.target_id(context) if allow_edits else None
    if allow_edits and not target:
        raise ValueError("Choose a texture set before allowing layer edits.")
    device = "opd_" + secrets.token_hex(32)
    connection = Connection("", workshop.OUTPUT, mcp=True)
    token = "opm_" + hashlib.sha256(device.encode()).hexdigest()
    authorized = target
    expires = time.monotonic() + 7200
    label = "Connecting…"
    connection.send({"device": device})
    bpy.app.timers.register(tick, first_interval=0.1)


def config():
    return json.dumps(
        {
            "mcpServers": {
                "openpainter": {"url": ENDPOINT, "headers": {"Authorization": "Bearer " + token}}
            }
        },
        indent=2,
    )


def disconnect(message="Disconnected", timer=False):
    global connection, token, authorized, label, creations, pending, answer
    if not timer and bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    if connection:
        connection.close()
    connection = None
    token = ""
    authorized = None
    pending = answer = None
    creations = 0
    received.clear()
    label = message


class OP_OT_workshop_commit(bpy.types.Operator):
    bl_idname = "open_painter.workshop_commit"
    bl_label = "Append Paired Material"
    bl_options = {"UNDO", "INTERNAL"}

    def execute(self, context):
        global answer
        if pending is None or not authorized:
            return {"CANCELLED"}
        answer = workshop.run(context, "create_texture", pending, authorized)
        return {"FINISHED"}


def dispatch(job):
    global pending, answer, creations
    if not re.fullmatch("[0-9a-f]{32}", job.get("id", "")) or job["id"] in received:
        return {"error": "Invalid or duplicate job."}
    if len(received) >= 512:
        return {"error": "Session request limit reached. Reconnect in Blender."}
    received.add(job["id"])
    name, args = job.get("tool"), job.get("args")
    if name == "create_texture":
        if creations >= 32:
            return {"error": "Local file limit reached. Reconnect in Blender to continue."}
        if isinstance(args, dict) and args.get("apply_to_set") is True:
            if not authorized or authorized != workshop.target_id(bpy.context):
                return {"error": "Enable layer edits and select the authorized texture set."}
            try:
                pending = args
                answer = None
                if "FINISHED" not in bpy.ops.open_painter.workshop_commit():
                    raise ValueError("Could not apply material")
                creations += 1
                return answer
            finally:
                pending = answer = None
    result = workshop.run(bpy.context, name, args, authorized)
    if name == "create_texture":
        creations += 1
    return result


def tick():
    global label
    if not connection:
        return None
    if time.monotonic() >= expires or not bpy.app.online_access:
        disconnect("Session ended", timer=True)
        redraw()
        return None
    try:
        for event in connection.poll():
            kind = event["event"]
            if kind == "ready":
                label = "Connected · local rendering"
            elif kind == "reconnecting":
                label = "Reconnecting…"
            elif kind == "request":
                job = event["job"]
                try:
                    if time.monotonic() - event["arrived"] > 45:
                        result = {"error": "Blender was busy. No changes were made."}
                    else:
                        result = dispatch(job)
                except Exception as exc:
                    # Keep OS paths, exception details and scene data inside Blender.
                    workshop.status = str(exc)[:180]
                    result = {
                        "error": "Open Painter rejected the request. Check recipe values and Blender's Workshop panel."
                    }
                connection.send({"id": job["id"], "result": result})
            redraw()
    except (ValueError, OSError, RuntimeError, KeyError, TypeError):
        disconnect("Session stopped. Reconnect to retry.", timer=True)
        redraw()
        return None
    return 0.12


@persistent
def close_session(_=None):
    disconnect()
    workshop.cleanup()


def register():
    bpy.app.handlers.load_pre.append(close_session)


def unregister():
    if close_session in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(close_session)
    close_session()
