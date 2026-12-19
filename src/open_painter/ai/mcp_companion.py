"""Outbound HTTPS only. Standalone, stdlib worker with no scene or engine access."""

import hmac
import http.client
import json
import os
import select
import socket
import ssl
import sys
import time

from protocol import VERSION, encode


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


def main():
    config = json.loads(sys.stdin.buffer.readline(16384))
    secret = config["token"]
    with socket.create_connection(("127.0.0.1", int(config["port"])), timeout=15) as parent:
        stream = parent.makefile("rb")

        def emit(**message):
            parent.sendall(encode(message))

        def receive():
            data = json.loads(stream.readline(65536))
            if not hmac.compare_digest(data.pop("token", ""), secret):
                raise ValueError("Unauthorized session")
            return data

        emit(event="hello", token=secret, version=VERSION)
        device = receive()["device"]
        context = tls()
        body = {"hello": True}
        retry = 1
        deadline = time.monotonic() + 7200
        while time.monotonic() < deadline:
            # Blender can exit while the helper is in a long poll. Exit even
            # when no further jobs arrive to reveal the closed parent socket.
            if select.select([parent], [], [], 0)[0] and not parent.recv(1, socket.MSG_PEEK):
                return
            connection = http.client.HTTPSConnection(
                "mcp.openpainter.dev", timeout=24, context=context
            )
            try:
                connection.request(
                    "POST",
                    "/bridge/poll",
                    body=json.dumps(body, allow_nan=False).encode(),
                    headers={
                        "Authorization": "Bearer " + device,
                        "Content-Type": "application/json",
                    },
                )
                reply = connection.getresponse()
                if reply.status != 200:
                    if reply.status == 409:
                        body = {}
                    raise OSError("Relay unavailable")
                raw = reply.read(32769)
                if len(raw) > 32768:
                    raise ValueError("Relay response too large")
                job = json.loads(raw)
            except (OSError, ValueError, http.client.HTTPException):
                emit(event="reconnecting")
                time.sleep(retry)
                retry = min(15, retry * 2)
                continue
            finally:
                connection.close()
            if retry != 1 or job.get("ready"):
                emit(event="ready")
            retry = 1
            body = {}
            if "id" in job:
                # Never forward credentials, replies from other requests or arbitrary IPC actions.
                emit(event="request", job=job, arrived=time.monotonic())
                parent.settimeout(90)
                result = receive()
                if result.get("id") != job["id"]:
                    return
                body = {"id": job["id"], "result": result["result"]}


if __name__ == "__main__":
    main()
