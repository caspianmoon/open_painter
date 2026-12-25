"""Export the declarative tool table. The public service receives no engine code."""

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PUBLIC = (
    "__init__.py",
    "requirements.txt",
    "server.py",
    "index.html",
    "tools.json",
    "prompts.json",
)


def manifest():
    sys.path.insert(0, str(ROOT / "src"))
    from open_painter.studio.contract import public

    return json.dumps(public(), indent=2) + "\n"


def prompts():
    """The first messages the add-on's panel offers, published as MCP prompts."""
    sys.path.insert(0, str(ROOT / "src"))
    from open_painter.studio.clients import PROMPTS

    rows = [dict(name=key.lower(), title=title, text=text) for key, title, text in PROMPTS]
    return json.dumps(rows, indent=2) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] == ["--schema"]:
        (HERE / "tools.json").write_text(manifest())
        (HERE / "prompts.json").write_text(prompts())
    else:
        dest = Path(sys.argv[1])
        if (HERE / "tools.json").read_text() != manifest() or (
            HERE / "prompts.json"
        ).read_text() != prompts():
            raise SystemExit("Tool schema changed. Run mcp_server/stage.py --schema first.")
        dest.mkdir(exist_ok=False)
        for name in ("Dockerfile", "railway.toml"):
            shutil.copy(HERE / name, dest)
        shutil.copy(ROOT / "LICENSE", dest)
        (dest / HERE.name).mkdir()
        for name in PUBLIC:
            shutil.copy(HERE / name, dest / HERE.name)
        print(dest.resolve())
