# Open Painter MCP relay

See the [artist guide](../docs/mcp.md) for pairing and material controls.

The service accepts MCP over Streamable HTTP at [mcp.openpainter.dev/mcp](https://mcp.openpainter.dev/mcp).
The renderer, all presets, image codecs, mesh analysis, layer editing and file writes
live in the Blender add-on. The server exposes no asset route or rendering fallback.
The official hosted service requires Materials+ or a paid Teams plan. Local
development on loopback works without a subscription.

## Protocol

- Blender starts a short-lived companion with the existing authenticated loopback IPC.
  The device capability is random and passed through IPC. Its SHA-256 digest with a
  distinct prefix is the client bearer token. Both stay out of process arguments.
- With the public host configured, every dispatch checks the account service using
  only the first 24 hex digits of SHA-256 of `openpainter-mcp-v1:` followed by
  the client token. A matching, listening device is required even to get the
  approval link. This identifier cannot be used as a token. A signed-in subscriber
  must approve it on the website. Missing approval, revocation, expiry or an
  unavailable verification service prevents dispatch. No positive decision is cached.
- The companion uses outbound HTTPS long polls. Each paired identity has at most
  one waiting poll and one in-flight job. The relay discards disconnected requests
  and replies with no matching job. A timeout has an unknown local outcome. Avoid
  automatic retries for creation.
- The add-on validates every request again, pins permission to the paired scene and the
  sets the session may edit, and hands scene writes to an undoable main-thread Blender
  operator. Errors returned over the network exclude Blender exception details.
- Work that takes longer than 45 seconds answers with `status: Running`. The client
  follows it with `job_status`, which returns the progress and then the result. A result
  that was read gives way to the next request, so `job_status` never answers a request
  with a job older than it.
- A picture is an MCP image block. A device can send a large reply only while a request
  of its own client is waiting for one.
- The relay holds only transient routing state in one process. Keep one worker and
  one replica. Do not log authorization headers or request bodies.

## The tool table

`src/open_painter/studio/contract.py` defines every tool once. The relay serves a copy,
`mcp_server/tools.json`, and reads it at start. After changing the contract, write the
copy again and restart the relay. `test_mcp.py` fails when the two differ.
The same command writes `mcp_server/prompts.json`, the first messages the add-on's panel
offers, which the relay publishes as MCP prompts.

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
PYTHONPATH=src:. .venv/bin/python -m unittest mcp_server.test_mcp mcp_server.test_access
.venv/bin/python -m mcp_server.server
```

In a second terminal, run the official client against the loopback relay.

```sh
.venv/bin/python mcp_server/smoke.py http://127.0.0.1:8000
python3 scripts/run_selected_tests.py "$PWD/mcp_server/check_blender.py"
python3 scripts/run_selected_tests.py mcp_mesh_tools.py
```

The optional Blender test pairs a disposable isolated Blender session with the
loopback relay and creates an editable material under `.blender-test`.
It enables networking for that process only. To test a paid hosted session,
set `OPEN_PAINTER_RELAY=https://mcp.openpainter.dev` and approve the displayed
setup link within one minute. This replaces any existing approval on that account.
The hosted smoke test below checks the unpaid boundary without an account.
Set `OP_MCP_TEST_ZIP` to the absolute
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
