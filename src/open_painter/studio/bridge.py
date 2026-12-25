"""Main-thread dispatcher. A session lives only in memory and ends on file change."""

import hashlib
import json
import os
import re
import secrets
import time

import bpy
from bpy.app.handlers import persistent

from ..ai.protocol import relay
from ..ai.session import redraw
from ..ai.transport import Connection
from . import tools, workshop
from .session import Session

IDLE = 2 * 3600
LIFETIME = 8 * 3600
MAX_REQUESTS = 2000
MAX_FILES = 96
# Tools that write new files each time.
WRITERS = ("create_texture", "export_textures", "render_view")
connection = None
token = ""
session = None
label = "Disconnected"
expires = ends = 0
received = set()
written = 0
pending = None
answer = None
SLICE = 0.04  # seconds of job work per tick
job = None  # (request id, tool name, generator) of the job in progress


def endpoint():
    secure, host = relay(os.environ)
    return f"{'https' if secure else 'http'}://{host}/mcp"


def connect(context, allow_edits=False, allow_setup=False, share_previews=False):
    global connection, token, session, expires, ends, label
    if not bpy.app.online_access:
        raise ValueError("Enable Allow Online Access in Blender preferences first.")
    if connection:
        raise ValueError("A session is already connected.")
    target = workshop.target_id(context) if allow_edits else None
    if allow_edits and not target and not allow_setup:
        raise ValueError("Choose a texture set before allowing layer edits.")
    device = "opd_" + secrets.token_hex(32)
    connection = Connection("", workshop.OUTPUT, mcp=True)
    token = "opm_" + hashlib.sha256(device.encode()).hexdigest()
    # Scene setup makes new sets, which would be no use without editing them.
    grants = {"SET": allow_edits or allow_setup, "SCENE": allow_setup, "VIEWS": share_previews}
    session = Session(context, [k for k, on in grants.items() if on], target[1] if target else None)
    expires, ends = time.monotonic() + IDLE, time.monotonic() + LIFETIME
    label = "Connecting…"
    connection.send({"device": device})
    bpy.app.timers.register(tick, first_interval=0.1)


def config():
    return json.dumps(
        {
            "mcpServers": {
                "openpainter": {
                    "url": endpoint(),
                    "headers": {"Authorization": "Bearer " + token},
                }
            }
        },
        indent=2,
    )


def disconnect(message="Disconnected", timer=False, closing=False):
    """``closing``: the file goes away as well, and its undo steps with it."""
    global connection, token, session, label, written, pending, answer, job
    if not timer and bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    if job:
        _, _, steps = job
        job = None
        steps.close()
        if not closing:
            keep_maps()
    if connection:
        connection.close()
    connection = None
    token = ""
    session = None
    pending = answer = None
    written = 0
    received.clear()
    label = message


class OP_OT_workshop_commit(bpy.types.Operator):
    bl_idname = "open_painter.workshop_commit"
    bl_label = "Paired Assistant Change"
    bl_options = {"UNDO", "INTERNAL"}

    def execute(self, context):
        global answer
        if pending is None or session is None:
            return {"CANCELLED"}
        try:
            answer = tools.start(session, context, *pending)
        except Exception as error:
            # Reported by dispatch. A cancelled operator leaves no undo step.
            answer = error
            return {"CANCELLED"}
        return {"FINISHED"}


def committed(name, args):
    """Run one edit as a single undo step for the artist."""
    global pending, answer
    pending, answer = (name, args), None
    try:
        # An operator that Python calls leaves no undo step unless the call asks for one.
        bpy.ops.open_painter.workshop_commit("EXEC_DEFAULT", True)
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            raise ValueError("Blender could not run this now.")
        return answer
    finally:
        pending = answer = None


def failed(name, error):
    workshop.status = str(error)[:180]
    if name in tools.RECIPE_TOOLS:
        # Keep OS paths, exception details and scene data inside Blender.
        return {
            "error": "Open Painter rejected the request. Check recipe values and Blender's Workshop panel."
        }
    if isinstance(error, ValueError):
        return {"error": tools.message(error)}
    return {"error": "Open Painter could not finish this. Details are in Blender's Workshop panel."}


def dispatch(request):
    """The result of a request, or None when it continues as a job."""
    global written, job, expires
    if session is None or not re.fullmatch("[0-9a-f]{32}", request.get("id", "")):
        return {"error": "Invalid job."}
    if request["id"] in received:
        return {"error": "Duplicate job."}
    if len(received) >= MAX_REQUESTS:
        return {"error": "Session request limit reached. Reconnect in Blender."}
    if job:
        return {"error": "Blender is still working on another request. Call job_status."}
    received.add(request["id"])
    expires = time.monotonic() + IDLE
    name, args = request.get("tool"), request.get("args")
    if name not in tools.TOOLS or type(args) is not dict:
        return {"error": "Unsupported request."}
    if name in WRITERS and written >= MAX_FILES:
        return {"error": "Local file limit reached. Reconnect in Blender to continue."}
    applies = name == "create_texture" and args.get("apply_to_set") is True
    if applies and (
        not session.allows("SET")
        or workshop.target_id(bpy.context) != (session.scene, session.current)
    ):
        return {"error": "Enable layer edits and select the authorized texture set."}
    try:
        if name in tools.EDITS or applies:
            result = committed(name, args)
        else:
            result = tools.start(session, bpy.context, name, args)
    except Exception as error:
        return failed(name, error)
    if name in WRITERS:
        written += 1
    if tools.is_job(result):
        job = (request["id"], name, result)
        workshop.status = "Working: " + name.replace("_", " ")
        return None
    return result


def reply(identifier, **message):
    try:
        connection.send(dict(id=identifier, **message))
    except ValueError:
        connection.send(
            {
                "id": identifier,
                "result": {"error": "The result is too large. Ask for less at once."},
            }
        )


def advance():
    """A short slice of the running job.

    It stops when the job names a new stage: that stage may block for a while, so its name has
    to reach the companion first.
    """
    global job
    identifier, name, steps = job
    until = time.monotonic() + SLICE
    try:
        while True:
            progress = str(next(steps))
            if workshop.status != progress:
                workshop.status = progress
                reply(identifier, progress=progress)
                return
            if time.monotonic() >= until:
                return
    except StopIteration as done:
        job = None
        workshop.status = name.replace("_", " ").capitalize() + " finished"
        keep_maps()
        reply(identifier, result=done.value)
    except Exception as error:
        job = None
        keep_maps()
        reply(identifier, result=failed(name, error))


def keep_maps():
    """One undo step for the maps a bake has stored, also when it stopped before the last one.

    Without it the artist's next undo would take the maps back together with their own change.
    """
    if session is None or not session.landed:
        return
    session.landed = 0
    try:
        bpy.ops.ed.undo_push(message="Paired Bake")
    except RuntimeError:
        pass  # No undo stack in this context.


def tick():
    global label
    if not connection:
        return None
    now = time.monotonic()
    if now >= min(expires, ends) and not job or not bpy.app.online_access:
        disconnect("Session ended", timer=True)
        redraw()
        return None
    try:
        events = connection.poll()
        if job:
            advance()
            redraw()
        for event in events:
            kind = event["event"]
            if kind == "ready":
                label = "Connected · local rendering"
            elif kind == "reconnecting":
                label = "Reconnecting…"
            elif kind == "request":
                request = event["job"]
                if time.monotonic() - event["arrived"] > 40:
                    result = {"error": "Blender was busy. No changes were made."}
                else:
                    result = dispatch(request)
                if result is not None:
                    reply(request["id"], result=result)
            redraw()
    except (ValueError, OSError, RuntimeError, KeyError, TypeError):
        disconnect("Session stopped. Reconnect to retry.", timer=True)
        redraw()
        return None
    return 0.02 if job else 0.12


@persistent
def close_session(_=None):
    disconnect(closing=True)
    workshop.cleanup()


def register():
    bpy.app.handlers.load_pre.append(close_session)


def unregister():
    if close_session in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(close_session)
    close_session()
