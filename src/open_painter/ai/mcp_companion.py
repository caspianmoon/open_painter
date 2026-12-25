"""Outbound HTTPS only. Standalone, stdlib worker with no scene or engine access.

Blender works on its main thread and can be silent for minutes while it bakes. This process keeps
the session answering: a request that takes longer than ``HOLD`` becomes a job, and job_status
returns its progress and then its result.
"""

import hmac
import http.client
import json
import os
import select
import socket
import ssl
import sys
import time

from protocol import MAX_MESSAGE, VERSION, Decoder, encode, relay

HOLD = 45  # Below the relay's own reply timeout.
MAX_REQUEST = 320 * 1024
MAX_REPLY = 3 * 1024 * 1024
LIFETIME = 8 * 3600


def tls():
    context = ssl.create_default_context()
    # Standalone Blender Python on macOS can have an empty bundled trust store.
    if (
        not context.get_ca_certs()
        and sys.platform == "darwin"
        and os.path.isfile("/etc/ssl/cert.pem")
    ):
        context.load_verify_locations("/etc/ssl/cert.pem")
    return context


class Closed(Exception):
    pass


class Blender:
    """The authenticated loopback line to the add-on, readable without blocking."""

    def __init__(self, parent, secret):
        self.parent, self.secret = parent, secret
        self.decoder = Decoder()
        self.inbox = []

    def emit(self, **message):
        self.parent.settimeout(30)
        self.parent.sendall(encode(message))

    def pump(self, timeout=0.0):
        """Collect what Blender sent, waiting at most ``timeout`` for something to arrive."""
        while select.select([self.parent], [], [], timeout)[0]:
            data = self.parent.recv(65536)
            if not data:
                raise Closed()
            self.decoder.feed(data)
            while (message := self.decoder.pop()) is not None:
                if not hmac.compare_digest(str(message.pop("token", "")), self.secret):
                    raise ValueError("Unauthorized session")
                self.inbox.append(message)
            timeout = 0.0

    def take(self):
        messages, self.inbox = self.inbox, []
        return messages


class Desk:
    """Matches requests to Blender's answers. One request at a time, and none is repeated."""

    def __init__(self, blender, hold=HOLD):
        self.blender, self.hold = blender, hold
        self.job = None  # the request Blender is working on
        self.last = None  # the last finished job that outlived its request
        self.seen = False  # job_status has answered with ``last``
        self.direct = False  # a request has answered within its hold

    def collect(self):
        for message in self.blender.take():
            if self.job is None or message.get("id") != self.job["id"]:
                continue
            if "progress" in message:
                self.job["progress"] = str(message["progress"])[:160]
            elif isinstance(message.get("result"), dict):
                self.job["result"] = message["result"]

    def wait(self):
        """The current job's result, or None when it is still running after ``hold`` seconds."""
        end = time.monotonic() + self.hold
        while True:
            self.collect()
            if self.job["result"] is not None:
                done, self.job = self.job, None
                return done
            remaining = end - time.monotonic()
            if remaining <= 0:
                return None
            self.blender.pump(min(remaining, 1.0))

    def running(self):
        return {
            "status": "Running",
            "tool": self.job["tool"],
            "progress": self.job["progress"],
            "message": "Blender is still working. Call job_status for the result.",
        }

    def settle(self):
        """Keep a job that finished while nobody was waiting for it."""
        self.collect()
        if self.job and self.job["result"] is not None:
            self.last, self.job, self.seen = self.job, None, False

    def status(self):
        self.settle()
        if self.job:
            done = self.wait()
            if done is None:
                return self.running()
            self.last = done
        if self.last is None:
            if self.direct:
                return {
                    "status": "Idle",
                    "message": "No job is running: the last request answered at once.",
                }
            return {"status": "Idle", "message": "No job has run in this session."}
        self.seen = True
        result = self.last["result"]
        return result if "error" in result else dict({"tool": self.last["tool"]}, **result)

    def handle(self, request):
        name = request.get("tool")
        if name == "job_status":
            return self.status()
        self.settle()
        if self.job:
            if name == "connection_status":
                return dict(self.running(), connected=True)
            return {
                "error": f"Blender is still working on {self.job['tool']} "
                f"({self.job['progress']}). Call job_status first."
            }
        if self.seen:
            # A result that was read gives way to newer work, so job_status never answers a
            # request with a job older than it. One nobody read yet stays to be read.
            self.last, self.seen = None, False
        self.job = dict(id=request["id"], tool=name, progress="Starting", result=None)
        # Never forward credentials, replies from other requests or arbitrary IPC actions.
        self.blender.emit(event="request", job=request, arrived=time.monotonic())
        done = self.wait()
        if done is None:
            return self.running()
        self.direct = True
        return done["result"]


def packed(identifier, result):
    body = json.dumps({"id": identifier, "result": result}, allow_nan=False).encode()
    if len(body) > MAX_REPLY:
        result = {"error": "The result is too large to send. Ask for less at once."}
        body = json.dumps({"id": identifier, "result": result}).encode()
    return body


def main():
    config = json.loads(sys.stdin.buffer.readline(16384))
    secret = config["token"]
    secure, host = relay(os.environ)
    with socket.create_connection(("127.0.0.1", int(config["port"])), timeout=15) as parent:
        blender = Blender(parent, secret)
        blender.emit(event="hello", token=secret, version=VERSION)
        while not blender.inbox:
            blender.pump(15)
        device = blender.take()[0]["device"]
        desk = Desk(blender)
        context = tls() if secure else None
        body = b'{"hello": true}'
        retry = 1
        deadline = time.monotonic() + LIFETIME
        while time.monotonic() < deadline:
            # Blender can exit while the helper is in a long poll. Exit even
            # when no further jobs arrive to reveal the closed parent socket.
            blender.pump()
            connection = (
                http.client.HTTPSConnection(host, timeout=24, context=context)
                if secure
                else http.client.HTTPConnection(host, timeout=24)
            )
            try:
                connection.request(
                    "POST",
                    "/bridge/poll",
                    body=body,
                    headers={
                        "Authorization": "Bearer " + device,
                        "Content-Type": "application/json",
                    },
                )
                reply = connection.getresponse()
                if reply.status != 200:
                    if reply.status in (409, 413):
                        body = b"{}"
                    raise OSError("Relay unavailable")
                raw = reply.read(MAX_REQUEST + 1)
                if len(raw) > MAX_REQUEST:
                    raise ValueError("Relay response too large")
                job = json.loads(raw)
            except (OSError, ValueError, http.client.HTTPException):
                blender.emit(event="reconnecting")
                time.sleep(retry)
                retry = min(15, retry * 2)
                continue
            finally:
                connection.close()
            if retry != 1 or job.get("ready"):
                blender.emit(event="ready")
            retry = 1
            body = b"{}"
            if "id" in job:
                body = packed(job["id"], desk.handle(job))


assert MAX_REPLY < MAX_MESSAGE

if __name__ == "__main__":
    try:
        main()
    except Closed:
        pass
