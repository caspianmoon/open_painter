"""What an artist pastes into their assistant to pair it: one setup per client, and first prompts.

Plain data and text, no Blender: the panel copies these to the clipboard and the relay's page
shows the same ones. Every setup carries the session token, so it is a private credential.
"""

import json
import sys

NAME = "openpainter"

# key, name in the menu, where the copied text goes.
CLIENTS = (
    (
        "CLAUDE_CODE",
        "Claude Code",
        "Run both lines in a terminal, then start Claude Code. The first clears the key of an "
        "earlier session and may say there is none",
    ),
    (
        "CLAUDE",
        "Claude (desktop and web)",
        "In Claude: Customize > Connectors > Add custom connector. Enter the name and address, "
        "choose API key as sign-in, sent as Authorization: Bearer, and paste the key",
    ),
    ("CURSOR", "Cursor", "Paste into ~/.cursor/mcp.json, or .cursor/mcp.json in a project"),
    (
        "VS_CODE",
        "VS Code",
        "Paste into .mcp.json in the workspace, or ~/.copilot/mcp-config.json. An older VS Code "
        'reads .vscode/mcp.json, with "servers" in place of "mcpServers"',
    ),
    (
        "CODEX",
        "Codex",
        "Run both lines in a terminal (PowerShell on Windows), then start Codex from that terminal",
    ),
    ("GEMINI", "Gemini CLI", "Paste into ~/.gemini/settings.json"),
    ("ZED", "Zed", "Paste into Zed's settings.json"),
    ("OTHER", "Another client", "Paste where your client keeps its MCP servers"),
)
LABELS = {key: label for key, label, _ in CLIENTS}
WHERE = {key: where for key, _, where in CLIENTS}


def setup(client, url, token, windows=None):
    """The text that connects one client to this session, for the artist's own system."""
    if windows is None:
        windows = sys.platform == "win32"
    bearer = "Bearer " + token
    headers = {"Authorization": bearer}

    def servers(entry, group="mcpServers"):
        return json.dumps({group: {NAME: entry}}, indent=2)

    if client == "CLAUDE_CODE":
        # Claude Code keeps the key itself and refuses a name it already has, so the entry of
        # an earlier session goes first. User scope: there in whichever folder it starts.
        return (
            f"claude mcp remove {NAME}\n"
            f"claude mcp add --scope user --transport http {NAME} {url} "
            f'--header "Authorization: {bearer}"'
        )
    if client == "CLAUDE":
        return f"Name: Open Painter\nAddress: {url}\nAPI key: {token}"
    if client == "VS_CODE":
        return servers(dict(type="http", url=url, headers=headers))
    if client == "CODEX":
        # Codex keeps the variable's name and reads the key from the terminal it starts in.
        variable = "OPEN_PAINTER_TOKEN"
        define = f'$env:{variable} = "{token}"' if windows else f'export {variable}="{token}"'
        return f"{define}\ncodex mcp add {NAME} --url {url} --bearer-token-env-var {variable}"
    if client == "GEMINI":
        return servers(dict(httpUrl=url, headers=headers))
    if client == "ZED":
        return servers(dict(url=url, headers=headers), "context_servers")
    if client in ("CURSOR", "OTHER"):
        return servers(dict(url=url, headers=headers))
    raise ValueError(f"Unknown client {client}")


# key, name in the menu, the message to send the assistant.
PROMPTS = (
    (
        "TEXTURE",
        "Texture this model",
        "Texture the model in my Blender scene with the Open Painter tools. Read describe_fields "
        "topic workflow first and follow it. The model is: [what it is, what it is made of, how "
        "old it is and where it has been]. Use the library's smart materials, keep every part "
        "physically plausible, and show me renders from two sides and one close-up before you "
        "call it done. Tell me plainly what is still weak.",
    ),
    (
        "REFERENCE",
        "Match a reference",
        "Texture the model in my Blender scene with the Open Painter tools so it matches the "
        "reference I attach. Read describe_fields topic workflow first. Name each material you "
        "see in the reference, pick the nearest library smart material for it, then compare your "
        "render with the reference part by part and correct what differs.",
    ),
    (
        "AGE",
        "Age and weather it",
        "My model in Blender already has materials in Open Painter. Make it look used: [how "
        "many years, indoors or outdoors, handled or neglected]. Read describe_fields topic "
        "workflow, then add wear on edges, dirt in recesses, dust on top faces and stains below "
        "seams, each on its own layer so I can turn it down. Show me before and after renders.",
    ),
    (
        "REVIEW",
        "Review like an art director",
        "Review the Open Painter material on my Blender model as a AAA art director would. "
        "Render it from two sides and close up, show the roughness and base color maps, and run "
        "measure_material. List what breaks physically based rules or looks flat, fix what you "
        "can on your own layers, and tell me what you would still change.",
    ),
    (
        "EXPORT",
        "Export for a game engine",
        "Export the Open Painter texture set on my Blender model for [Unreal, Unity or Godot] at "
        "[2048 or 4096]. First tell me its texel density at that size, which get_material "
        "reports, and run the bake check, run_action bake_doctor, if I allowed scene setup. "
        "Then export, read the export's note, and give me the folder and the list of maps.",
    ),
)
PROMPT_LABELS = {key: label for key, label, _ in PROMPTS}
PROMPT_TEXT = {key: text for key, _, text in PROMPTS}
