# Open Painter MCP relay

See the [artist guide](../docs/mcp.md) for pairing and material controls.

The service accepts MCP over Streamable HTTP at [mcp.openpainter.dev/mcp](https://mcp.openpainter.dev/mcp).
The renderer, all presets, image codecs, mesh analysis, layer editing and file writes
live in the Blender add-on. The server exposes no asset route or rendering fallback.

## Protocol

- Blender starts a short-lived companion with the existing authenticated loopback IPC.
  The device capability is random and passed through IPC. Its SHA-256 digest with a
  distinct prefix is the client bearer token. Both stay out of process arguments.
- The companion uses outbound HTTPS long polls. Each paired identity has at most
  one waiting poll and one in-flight job. The relay discards disconnected requests
  and replies with no matching job. A timeout has an unknown local outcome. Avoid
  automatic retries for creation.
- The add-on validates every request again, pins permission to the paired scene and the
  sets the session may edit, and hands scene writes to an undoable main-thread Blender
  operator. Errors returned over the network exclude Blender exception details.
- Work that takes longer than 45 seconds answers with `status: Running`. The client
  follows it with `job_status`, which returns the progress and then the result.
- A picture is an MCP image block. A device can send a large reply only while a request
  of its own client is waiting for one.
- The relay holds only transient routing state in one process. Keep one worker and
  one replica. Do not log authorization headers or request bodies.

## The tool table

`src/open_painter/studio/contract.py` defines every tool once. The relay serves a copy,
`mcp_server/tools.json`, and reads it at start. After changing the contract, write the
copy again and restart the relay. `test_mcp.py` fails when the two differ.

```sh
.venv/bin/python mcp_server/stage.py --schema
```

Deploy the relay before you release an add-on with new tools. Until then clients see
only the old table.

## Local verification

Use Python 3.13 with the relay requirements. The schema export and offline renderer
tests also need NumPy in the development environment. The production image does
not need it.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r mcp_server/requirements.txt numpy
PYTHONPATH=src:. .venv/bin/python -m unittest mcp_server.test_mcp
.venv/bin/python -m mcp_server.server
```

In a second terminal, run the official client against the loopback relay.

```sh
.venv/bin/python mcp_server/smoke.py http://127.0.0.1:8000
python3 scripts/run_selected_tests.py "$PWD/mcp_server/check_blender.py"
python3 scripts/run_selected_tests.py mcp_mesh_tools.py
```

The optional live test pairs a disposable isolated Blender session with the
official endpoint and creates an editable material under `.blender-test`.
It enables networking for that process only. Set `OPEN_PAINTER_RELAY` to
`http://127.0.0.1:8000` to use the loopback relay instead. Set `OP_MCP_TEST_ZIP` to the absolute
path of a trusted package to test its contents instead of the source tree.

```sh
.venv/bin/python mcp_server/check_pair.py
```

## Deployment

The hosted relay uses the dedicated Open Painter MCP service and the custom domain
`mcp.openpainter.dev`. The Dockerfile fixes the public host. It needs no website
credentials. Use the provider's port and `/health` check. The upload must come
from the staging allowlist. It contains just the relay, public tool schema, static
connection guide, dependency and deployment metadata and license.

```sh
.venv/bin/python mcp_server/stage.py --schema
stage="$(mktemp -d)/relay"
.venv/bin/python mcp_server/stage.py "$stage"
railway up "$stage" --path-as-root --project "$PROJECT_ID" --service "$SERVICE_ID" --environment "$ENVIRONMENT_ID"
.venv/bin/python mcp_server/smoke.py https://mcp.openpainter.dev
```
